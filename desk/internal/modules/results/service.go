package results

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"desk/internal/lib/s3"
	"desk/internal/modules/results/repository"
	"desk/internal/utils"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	transcriptCollection = "transcript"
	artifactsCollection  = "artifacts"
	maxArchiveBytes      = 25 << 20 // 25 MiB
)

type Service struct {
	pool         *pgxpool.Pool
	q            *repository.Queries
	storage      *s3.Client
	cursorSecret []byte
}

func NewService(pool *pgxpool.Pool, storage *s3.Client, cursorSecret []byte) *Service {
	return &Service{
		pool:         pool,
		q:            repository.New(pool),
		storage:      storage,
		cursorSecret: cursorSecret,
	}
}

func (s *Service) GetPostCall(ctx context.Context, userID, sessionID uuid.UUID) (*PostCallResponse, error) {
	sess, err := s.q.GetOwnedSession(ctx, repository.GetOwnedSessionParams{ID: sessionID, UserID: userID})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, err
	}

	if sess.Status != "ended" {
		return &PostCallResponse{
			SessionID: sessionID,
			Status:    "not_applicable",
			Tasks: PostCallTasks{
				ArchiveTranscript:     "not_applicable",
				ConversationSynthesis: "not_applicable",
				LearningAnalysis:      "not_applicable",
			},
		}, nil
	}

	jobs, err := s.q.ListPostCallJobs(ctx, sessionID)
	if err != nil {
		return nil, err
	}

	if len(jobs) == 0 {
		turnCount, err := s.q.CountFinalTranscriptTurns(ctx, sessionID)
		if err != nil {
			return nil, err
		}
		if turnCount == 0 {
			_, aerr := s.q.GetTranscriptArchive(ctx, sessionID)
			if errors.Is(aerr, pgx.ErrNoRows) {
				return &PostCallResponse{
					SessionID: sessionID,
					Status:    "not_applicable",
					Tasks: PostCallTasks{
						ArchiveTranscript:     "not_applicable",
						ConversationSynthesis: "not_applicable",
						LearningAnalysis:      "not_applicable",
					},
				}, nil
			}
		}
		return &PostCallResponse{
			SessionID: sessionID,
			Status:    "pending",
			Tasks: PostCallTasks{
				ArchiveTranscript:     "pending",
				ConversationSynthesis: "pending",
				LearningAnalysis:      "pending",
			},
		}, nil
	}

	tasks := PostCallTasks{
		ArchiveTranscript:     "pending",
		ConversationSynthesis: "pending",
		LearningAnalysis:      "pending",
	}
	for _, j := range jobs {
		switch j.TaskType {
		case "archive_transcript":
			tasks.ArchiveTranscript = j.Status
		case "conversation_synthesis":
			tasks.ConversationSynthesis = j.Status
		case "learning_analysis":
			tasks.LearningAnalysis = j.Status
		}
	}

	return &PostCallResponse{
		SessionID: sessionID,
		Status:    DerivePostCallStatus(tasks),
		Tasks:     tasks,
	}, nil
}

// DerivePostCallStatus computes the overall post-call state from the three task statuses.
func DerivePostCallStatus(t PostCallTasks) string {
	states := []string{t.ArchiveTranscript, t.ConversationSynthesis, t.LearningAnalysis}
	completed := 0
	for _, st := range states {
		switch st {
		case "pending", "queued", "running", "retry_wait":
			return "processing"
		case "completed":
			completed++
		}
	}
	switch completed {
	case 3:
		return "completed"
	case 0:
		return "failed"
	default:
		return "partial"
	}
}

func (s *Service) GetTranscript(ctx context.Context, userID, sessionID uuid.UUID, limit int, cursor string) (utils.ListData[TranscriptTurnResponse], error) {
	sess, err := s.q.GetOwnedSession(ctx, repository.GetOwnedSessionParams{ID: sessionID, UserID: userID})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return utils.ListData[TranscriptTurnResponse]{}, ErrNotFound
		}
		return utils.ListData[TranscriptTurnResponse]{}, err
	}
	if sess.Status != "ended" && sess.Status != "failed" {
		return utils.ListData[TranscriptTurnResponse]{}, ErrSessionNotFinal
	}

	filter := sessionID.String()
	var afterSeq int64
	if cursor != "" {
		cp, err := utils.DecodeCursor(s.cursorSecret, cursor, userID, transcriptCollection, filter)
		if err != nil {
			return utils.ListData[TranscriptTurnResponse]{}, err
		}
		afterSeq = cp.Seq
	}

	rows, err := s.q.ListTranscriptTurns(ctx, repository.ListTranscriptTurnsParams{
		SessionID:  sessionID,
		SequenceNo: afterSeq,
		Limit:      int32(limit + 1),
	})
	if err != nil {
		return utils.ListData[TranscriptTurnResponse]{}, err
	}

	var items []TranscriptTurnResponse
	if len(rows) > 0 {
		for _, r := range rows {
			items = append(items, TranscriptTurnResponse{
				SequenceNo:  r.SequenceNo,
				Speaker:     r.Speaker,
				Content:     r.Content,
				StartMs:     r.StartMs,
				EndMs:       r.EndMs,
				Interrupted: r.Interrupted,
				Citations:   ensureJSONArray(r.Citations),
			})
		}
	} else {
		// Fall back to verified S3 archive when DB turns have been pruned.
		archive, aerr := s.q.GetTranscriptArchive(ctx, sessionID)
		if aerr == nil {
			turns, ferr := s.loadArchiveTurns(ctx, archive.ObjectKey, archive.Checksum)
			if ferr != nil {
				return utils.ListData[TranscriptTurnResponse]{}, ferr
			}
			items = archivePage(turns, afterSeq, limit)
		} else if !errors.Is(aerr, pgx.ErrNoRows) {
			return utils.ListData[TranscriptTurnResponse]{}, aerr
		}
	}

	var nextCursor *string
	if len(items) > limit {
		items = items[:limit]
		last := items[limit-1]
		tok := utils.EncodeCursor(s.cursorSecret, utils.CursorPayload{
			OwnerID:    userID,
			Collection: transcriptCollection,
			Filter:     filter,
			Seq:        last.SequenceNo,
		})
		nextCursor = &tok
	}
	return utils.NewList(items, nextCursor), nil
}

func (s *Service) GetSessionArtifact(ctx context.Context, userID, sessionID uuid.UUID) (*SessionArtifactResponse, error) {
	if _, err := s.q.GetOwnedSession(ctx, repository.GetOwnedSessionParams{ID: sessionID, UserID: userID}); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, err
	}

	art, err := s.q.GetSessionArtifact(ctx, repository.GetSessionArtifactParams{
		SessionID: sessionID,
		UserID:    userID,
	})
	if err == nil {
		return &SessionArtifactResponse{
			Status: "completed",
			Artifact: &ArtifactItem{
				SessionID:           art.SessionID,
				Title:               art.Title,
				Description:         art.Description,
				Summary:             art.Summary,
				KeyPoints:           ensureJSONArray(art.KeyPoints),
				DetailedNotesMD:     art.DetailedNotesMd,
				UnresolvedQuestions: ensureJSONArray(art.UnresolvedQuestions),
				RevisionTopics:      ensureJSONArray(art.RevisionTopics),
				NextTopics:          ensureJSONArray(art.NextTopics),
				SourceReferences:    ensureJSONArray(art.SourceReferences),
			},
		}, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return nil, err
	}

	status, serr := s.q.GetSynthesisJobStatus(ctx, sessionID)
	if serr != nil {
		if errors.Is(serr, pgx.ErrNoRows) {
			return &SessionArtifactResponse{Status: "pending", Artifact: nil}, nil
		}
		return nil, serr
	}
	switch status {
	case "failed", "cancelled":
		return &SessionArtifactResponse{Status: "failed", Artifact: nil}, nil
	default:
		return &SessionArtifactResponse{Status: "pending", Artifact: nil}, nil
	}
}

func (s *Service) ListWorkspaceArtifacts(ctx context.Context, userID, workspaceID uuid.UUID, limit int, cursor string) (utils.ListData[ArtifactItem], error) {
	if _, err := s.q.CheckOwnedWorkspace(ctx, repository.CheckOwnedWorkspaceParams{ID: workspaceID, UserID: userID}); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return utils.ListData[ArtifactItem]{}, ErrNotFound
		}
		return utils.ListData[ArtifactItem]{}, err
	}

	type rowWithTime struct {
		item      ArtifactItem
		createdAt time.Time
	}
	var rows []rowWithTime
	filter := workspaceID.String()
	fetchLimit := int32(limit + 1)

	if cursor == "" {
		res, err := s.q.ListWorkspaceArtifactsFirst(ctx, repository.ListWorkspaceArtifactsFirstParams{
			WorkspaceID: workspaceID,
			UserID:      userID,
			Limit:       fetchLimit,
		})
		if err != nil {
			return utils.ListData[ArtifactItem]{}, err
		}
		for _, a := range res {
			rows = append(rows, rowWithTime{
				item: ArtifactItem{
					SessionID:           a.SessionID,
					Title:               a.Title,
					Description:         a.Description,
					Summary:             a.Summary,
					KeyPoints:           ensureJSONArray(a.KeyPoints),
					DetailedNotesMD:     a.DetailedNotesMd,
					UnresolvedQuestions: ensureJSONArray(a.UnresolvedQuestions),
					RevisionTopics:      ensureJSONArray(a.RevisionTopics),
					NextTopics:          ensureJSONArray(a.NextTopics),
					SourceReferences:    ensureJSONArray(a.SourceReferences),
				},
				createdAt: a.CreatedAt,
			})
		}
	} else {
		cp, err := utils.DecodeCursor(s.cursorSecret, cursor, userID, artifactsCollection, filter)
		if err != nil {
			return utils.ListData[ArtifactItem]{}, err
		}
		res, err := s.q.ListWorkspaceArtifactsAfter(ctx, repository.ListWorkspaceArtifactsAfterParams{
			WorkspaceID: workspaceID,
			UserID:      userID,
			CreatedAt:   cp.Timestamp,
			ID:          cp.ID,
			PageLimit:   fetchLimit,
		})
		if err != nil {
			return utils.ListData[ArtifactItem]{}, err
		}
		for _, a := range res {
			rows = append(rows, rowWithTime{
				item: ArtifactItem{
					SessionID:           a.SessionID,
					Title:               a.Title,
					Description:         a.Description,
					Summary:             a.Summary,
					KeyPoints:           ensureJSONArray(a.KeyPoints),
					DetailedNotesMD:     a.DetailedNotesMd,
					UnresolvedQuestions: ensureJSONArray(a.UnresolvedQuestions),
					RevisionTopics:      ensureJSONArray(a.RevisionTopics),
					NextTopics:          ensureJSONArray(a.NextTopics),
					SourceReferences:    ensureJSONArray(a.SourceReferences),
				},
				createdAt: a.CreatedAt,
			})
		}
	}

	var nextCursor *string
	if len(rows) > limit {
		rows = rows[:limit]
		last := rows[limit-1]
		tok := utils.EncodeCursor(s.cursorSecret, utils.CursorPayload{
			OwnerID:    userID,
			Collection: artifactsCollection,
			Filter:     filter,
			Timestamp:  last.createdAt,
			ID:         last.item.SessionID,
		})
		nextCursor = &tok
	}
	items := make([]ArtifactItem, len(rows))
	for i, r := range rows {
		items[i] = r.item
	}
	return utils.NewList(items, nextCursor), nil
}

func (s *Service) loadArchiveTurns(ctx context.Context, objectKey, expectedChecksum string) ([]TranscriptTurnResponse, error) {
	if s.storage == nil {
		return nil, ErrArchiveUnavail
	}
	data, _, err := s.storage.GetObject(ctx, objectKey, maxArchiveBytes)
	if err != nil {
		return nil, ErrArchiveUnavail
	}
	if expectedChecksum != "" && utils.SHA256Base64(data) != expectedChecksum && utils.SHA256Hex(data) != expectedChecksum {
		return nil, fmt.Errorf("%w: archive checksum mismatch", ErrArchiveUnavail)
	}
	var doc archiveDocument
	if err := json.Unmarshal(data, &doc); err == nil && doc.Turns != nil {
		return doc.Turns, nil
	}
	var turns []TranscriptTurnResponse
	if err := json.Unmarshal(data, &turns); err != nil {
		return nil, ErrArchiveUnavail
	}
	return turns, nil
}

func ensureJSONArray(raw []byte) json.RawMessage {
	if len(raw) == 0 {
		return json.RawMessage("[]")
	}
	return json.RawMessage(raw)
}

// Recall writes turns in sequence order. Keep one extra for cursor generation.
func archivePage(turns []TranscriptTurnResponse, afterSeq int64, limit int) []TranscriptTurnResponse {
	var page []TranscriptTurnResponse
	for _, turn := range turns {
		if turn.SequenceNo <= afterSeq {
			continue
		}
		turn.Citations = ensureJSONArray(turn.Citations)
		page = append(page, turn)
		if len(page) > limit {
			break
		}
	}
	return page
}
