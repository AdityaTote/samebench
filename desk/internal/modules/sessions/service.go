package sessions

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode/utf8"

	"desk/internal/lib/tokens"
	"desk/internal/modules/sessions/repository"
	"desk/internal/service"
	"desk/internal/utils"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	cursorCollection   = "sessions"
	maxInstructionRune = 4000
)

type Service struct {
	pool              *pgxpool.Pool
	q                 *repository.Queries
	tokens            *tokens.Manager
	cursorSecret      []byte
	tutorSignalingURL string
	setupTimeout      time.Duration
	grantTTL          time.Duration
}

type ServiceParams struct {
	Pool              *pgxpool.Pool
	Tokens            *tokens.Manager
	CursorSecret      []byte
	TutorSignalingURL string
	SetupTimeout      time.Duration
	GrantTTL          time.Duration
}

func NewService(p ServiceParams) *Service {
	return &Service{
		pool:              p.Pool,
		q:                 repository.New(p.Pool),
		tokens:            p.Tokens,
		cursorSecret:      p.CursorSecret,
		tutorSignalingURL: p.TutorSignalingURL,
		setupTimeout:      p.SetupTimeout,
		grantTTL:          p.GrantTTL,
	}
}

func (s *Service) Join(ctx context.Context, userID, workspaceID, idemKey uuid.UUID, reqHash, path string, req JoinRequest) (resp *JoinResponse, replayed bool, err error) {
	var initInstr *string
	if req.InitialInstruction != nil {
		trimmed := strings.TrimSpace(*req.InitialInstruction)
		if trimmed != "" {
			if utf8.RuneCountInString(trimmed) > maxInstructionRune {
				return nil, false, &ValidationError{Fields: []utils.FieldError{{Field: "initial_instruction", Reason: "Must be at most 4000 characters."}}}
			}
			initInstr = &trimmed
		}
	}

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, false, fmt.Errorf("begin join tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	if err := service.LockIdempotencyKey(ctx, tx, userID, "POST", path, idemKey); err != nil {
		return nil, false, err
	}

	// Idempotent replay handling.
	if existing, err := service.GetIdempotency(ctx, tx, userID, "POST", path, idemKey, reqHash); err == nil {
		var ref sessionIdempotencyRef
		if err := json.Unmarshal(existing.ResourceRefs, &ref); err != nil {
			return nil, false, err
		}
		sess, err := qtx.GetOwnedSessionForUpdate(ctx, repository.GetOwnedSessionForUpdateParams{
			ID:     ref.SessionID,
			UserID: userID,
		})
		if err != nil {
			return nil, false, ErrNotFound
		}
		if sess.Status == "connecting" &&
			sess.ActiveSessionID != nil && *sess.ActiveSessionID == sess.ID &&
			sess.SetupExpiresAt != nil && sess.SetupExpiresAt.After(sess.DbNow) &&
			sess.GrantConsumedAt == nil &&
			(sess.LeaseUntil == nil || !sess.LeaseUntil.After(sess.DbNow)) {
			grantID := uuid.New()
			grantExp := minTime(sess.DbNow.Add(s.grantTTL), *sess.SetupExpiresAt)
			updated, err := qtx.ReplaceSessionGrant(ctx, repository.ReplaceSessionGrantParams{
				ID:             sess.ID,
				UserID:         userID,
				GrantID:        &grantID,
				GrantExpiresAt: &grantExp,
			})
			if err != nil {
				return nil, false, fmt.Errorf("replace replay grant: %w", err)
			}
			if err := tx.Commit(ctx); err != nil {
				return nil, false, err
			}
			joinResp, err := s.signJoinResponse(ctx, userID, updated.WorkspaceID, updated.ID, updated.Status, derefInt32(updated.BudgetSeconds), grantID, grantExp, sess.DbNow, false)
			return joinResp, true, err
		}
		_ = tx.Commit(ctx)
		return nil, false, &SessionAlreadyStartedError{SessionID: ref.SessionID.String()}
	} else if !errors.Is(err, service.ErrIdempotencyNotFound) {
		return nil, false, err
	}

	// Admission policy check from dedicated cross-table query.
	facts, err := qtx.GetAdmissionFacts(ctx, repository.GetAdmissionFactsParams{
		ID:     workspaceID,
		UserID: userID,
	})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, false, ErrNotFound
		}
		return nil, false, fmt.Errorf("get admission facts: %w", err)
	}
	if err := evaluateAdmission(facts); err != nil {
		return nil, false, err
	}

	// Insert created session, then promote to connecting in the same tx so call_plan trigger claims slot & sets budget.
	created, err := qtx.InsertCreatedSession(ctx, repository.InsertCreatedSessionParams{
		UserID:             userID,
		WorkspaceID:        workspaceID,
		InitialInstruction: initInstr,
	})
	if err != nil {
		return nil, false, fmt.Errorf("insert created session: %w", err)
	}

	grantID := uuid.New()
	promoted, err := qtx.PromoteSessionToConnecting(ctx, repository.PromoteSessionToConnectingParams{
		ID:      created.ID,
		UserID:  userID,
		Column3: int32(s.setupTimeout.Seconds()),
		GrantID: &grantID,
		Column5: int32(s.grantTTL.Seconds()),
	})
	if err != nil {
		// Roll back and re-evaluate authorized facts to map ambiguous trigger rejection accurately.
		_ = tx.Rollback(context.Background())
		if latestFacts, ferr := s.q.GetAdmissionFacts(ctx, repository.GetAdmissionFactsParams{ID: workspaceID, UserID: userID}); ferr == nil {
			if aerr := evaluateAdmission(latestFacts); aerr != nil {
				return nil, false, aerr
			}
		}
		return nil, false, ErrCallInProgress
	}

	if err := service.SaveIdempotency(ctx, tx, userID, "POST", path, idemKey, reqHash, sessionIdempotencyRef{
		SessionID: promoted.ID,
	}); err != nil {
		return nil, false, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, false, fmt.Errorf("commit join tx: %w", err)
	}

	grantExp := time.Now().UTC().Add(s.grantTTL)
	if promoted.GrantExpiresAt != nil {
		grantExp = *promoted.GrantExpiresAt
	}
	joinResp, err := s.signJoinResponse(ctx, userID, promoted.WorkspaceID, promoted.ID, promoted.Status, derefInt32(promoted.BudgetSeconds), grantID, grantExp, time.Now().UTC(), true)
	if err != nil {
		return nil, false, err
	}
	return joinResp, false, nil
}

func (s *Service) RenewJoinToken(ctx context.Context, userID, sessionID uuid.UUID) (*JoinResponse, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, fmt.Errorf("begin renew token tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	sess, err := qtx.GetOwnedSessionForUpdate(ctx, repository.GetOwnedSessionForUpdateParams{
		ID:     sessionID,
		UserID: userID,
	})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, fmt.Errorf("lock session: %w", err)
	}

	if sess.ActiveSessionID == nil || *sess.ActiveSessionID != sess.ID {
		return nil, ErrNotJoinable
	}

	var deadline time.Time
	switch sess.Status {
	case "connecting":
		if sess.SetupExpiresAt == nil || !sess.SetupExpiresAt.After(sess.DbNow) {
			return nil, ErrNotJoinable
		}
		deadline = *sess.SetupExpiresAt
	case "reconnecting":
		if sess.ReconnectUntil == nil || !sess.ReconnectUntil.After(sess.DbNow) {
			return nil, ErrReconnectExpired
		}
		deadline = *sess.ReconnectUntil
	default:
		return nil, ErrNotJoinable
	}

	if sess.LeaseUntil != nil && sess.LeaseUntil.After(sess.DbNow) {
		return nil, ErrNotJoinable
	}

	grantID := uuid.New()
	grantExp := minTime(sess.DbNow.Add(s.grantTTL), deadline)
	updated, err := qtx.ReplaceSessionGrant(ctx, repository.ReplaceSessionGrantParams{
		ID:             sess.ID,
		UserID:         userID,
		GrantID:        &grantID,
		GrantExpiresAt: &grantExp,
	})
	if err != nil {
		return nil, fmt.Errorf("rotate grant: %w", err)
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}

	return s.signJoinResponse(ctx, userID, updated.WorkspaceID, updated.ID, updated.Status, derefInt32(updated.BudgetSeconds), grantID, grantExp, sess.DbNow, false)
}

func (s *Service) List(ctx context.Context, userID, workspaceID uuid.UUID, limit int, cursor string) (utils.ListData[SessionResponse], error) {
	if _, err := s.q.CheckOwnedWorkspace(ctx, repository.CheckOwnedWorkspaceParams{ID: workspaceID, UserID: userID}); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return utils.ListData[SessionResponse]{}, ErrNotFound
		}
		return utils.ListData[SessionResponse]{}, err
	}

	filter := workspaceID.String()
	fetchLimit := int32(limit + 1)
	var items []SessionResponse

	if cursor == "" {
		rows, err := s.q.ListWorkspaceSessionsFirst(ctx, repository.ListWorkspaceSessionsFirstParams{
			WorkspaceID: workspaceID,
			UserID:      userID,
			Limit:       fetchLimit,
		})
		if err != nil {
			return utils.ListData[SessionResponse]{}, err
		}
		for _, r := range rows {
			items = append(items, mapSession(r.ID, r.WorkspaceID, r.Title, r.Status, r.CreatedAt, r.StartedAt, r.EndedAt, r.ReconnectUntil, r.DurationSeconds, r.BudgetSeconds, r.EndReason))
		}
	} else {
		cp, err := utils.DecodeCursor(s.cursorSecret, cursor, userID, cursorCollection, filter)
		if err != nil {
			return utils.ListData[SessionResponse]{}, err
		}
		rows, err := s.q.ListWorkspaceSessionsAfter(ctx, repository.ListWorkspaceSessionsAfterParams{
			WorkspaceID: workspaceID,
			UserID:      userID,
			CreatedAt:   cp.Timestamp,
			ID:          cp.ID,
			PageLimit:   fetchLimit,
		})
		if err != nil {
			return utils.ListData[SessionResponse]{}, err
		}
		for _, r := range rows {
			items = append(items, mapSession(r.ID, r.WorkspaceID, r.Title, r.Status, r.CreatedAt, r.StartedAt, r.EndedAt, r.ReconnectUntil, r.DurationSeconds, r.BudgetSeconds, r.EndReason))
		}
	}

	var nextCursor *string
	if len(items) > limit {
		items = items[:limit]
		last := items[limit-1]
		tok := utils.EncodeCursor(s.cursorSecret, utils.CursorPayload{
			OwnerID:    userID,
			Collection: cursorCollection,
			Filter:     filter,
			Timestamp:  last.CreatedAt,
			ID:         last.SessionID,
		})
		nextCursor = &tok
	}
	return utils.NewList(items, nextCursor), nil
}

func (s *Service) Get(ctx context.Context, userID, sessionID uuid.UUID) (*SessionResponse, error) {
	r, err := s.q.GetSession(ctx, repository.GetSessionParams{ID: sessionID, UserID: userID})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, err
	}
	resp := mapSession(r.ID, r.WorkspaceID, r.Title, r.Status, r.CreatedAt, r.StartedAt, r.EndedAt, r.ReconnectUntil, r.DurationSeconds, r.BudgetSeconds, r.EndReason)
	return &resp, nil
}

func (s *Service) signJoinResponse(ctx context.Context, userID, workspaceID, sessionID uuid.UUID, status string, budget int32, grantID uuid.UUID, grantExp, now time.Time, failSetupOnError bool) (*JoinResponse, error) {
	tok, err := s.tokens.SignVoiceJoinToken(userID, workspaceID, sessionID, grantID, grantExp)
	if err != nil {
		if failSetupOnError && status == "connecting" {
			_ = s.q.FailUnconsumedGrantOnSignError(context.Background(), repository.FailUnconsumedGrantOnSignErrorParams{
				ID:      sessionID,
				UserID:  userID,
				GrantID: &grantID,
			})
		}
		return nil, ErrSigningFailed
	}
	expiresIn := int(grantExp.Sub(now).Seconds())
	if expiresIn < 1 {
		expiresIn = 1
	}
	if expiresIn > int(s.grantTTL.Seconds()) {
		expiresIn = int(s.grantTTL.Seconds())
	}
	return &JoinResponse{
		SessionID:     sessionID,
		WorkspaceID:   workspaceID,
		Status:        status,
		BudgetSeconds: budget,
		Voice: VoiceGrant{
			SignalingURL: s.tutorSignalingURL,
			JoinToken:    tok,
			ExpiresIn:    expiresIn,
		},
	}, nil
}

func evaluateAdmission(f repository.GetAdmissionFactsRow) error {
	if f.UserStatus != "active" {
		return ErrAccountRestricted
	}
	if f.EntitlementUserID == nil || f.VoiceLimitSeconds == nil || f.VoiceUsedSeconds == nil {
		return ErrNoEntitlement
	}
	if f.EntitlementExpiresAt != nil && !f.EntitlementExpiresAt.After(f.DbNow) {
		return ErrPlanExpired
	}
	if f.ActiveSessionID != nil {
		return ErrCallInProgress
	}
	if *f.VoiceUsedSeconds >= *f.VoiceLimitSeconds {
		return ErrVoiceLimitReached
	}
	if !f.HasReadySource {
		return ErrNoReadySource
	}
	return nil
}

func mapSession(id, wsID uuid.UUID, title *string, status string, createdAt time.Time, startedAt, endedAt, reconnectUntil *time.Time, duration int32, budget *int32, endReason *string) SessionResponse {
	return SessionResponse{
		SessionID:       id,
		WorkspaceID:     wsID,
		Title:           title,
		Status:          status,
		CreatedAt:       createdAt.UTC(),
		StartedAt:       utcPtr(startedAt),
		EndedAt:         utcPtr(endedAt),
		ReconnectUntil:  utcPtr(reconnectUntil),
		DurationSeconds: duration,
		BudgetSeconds:   budget,
		EndReason:       endReason,
	}
}

func utcPtr(t *time.Time) *time.Time {
	if t == nil {
		return nil
	}
	u := t.UTC()
	return &u
}

func minTime(a, b time.Time) time.Time {
	if a.Before(b) {
		return a
	}
	return b
}

func derefInt32(p *int32) int32 {
	if p == nil {
		return 0
	}
	return *p
}
