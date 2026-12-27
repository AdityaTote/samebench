package sources

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"strings"
	"time"
	"unicode/utf8"

	"desk/internal/lib/s3"
	"desk/internal/modules/sources/repository"
	"desk/internal/service"
	"desk/internal/utils"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	cursorCollection = "sources"
	maxTitleRunes    = 120
)

type Service struct {
	pool             *pgxpool.Pool
	q                *repository.Queries
	storage          *s3.Client
	cursorSecret     []byte
	sourceMaxBytes   int64
	uploadURLTTL     time.Duration
	pasteMaxChars    int
	pasteInlineBytes int
	allowedMIMEs     map[string]struct{}
	embeddingProfile string
	workExchange     string
	ingestRoutingKey string
}

type ServiceParams struct {
	Pool             *pgxpool.Pool
	Storage          *s3.Client
	CursorSecret     []byte
	SourceMaxBytes   int64
	UploadURLTTL     time.Duration
	PasteMaxChars    int
	PasteInlineBytes int
	AllowedMIMEs     map[string]struct{}
	EmbeddingProfile string
	WorkExchange     string
	IngestRoutingKey string
}

func NewService(p ServiceParams) *Service {
	return &Service{
		pool:             p.Pool,
		q:                repository.New(p.Pool),
		storage:          p.Storage,
		cursorSecret:     p.CursorSecret,
		sourceMaxBytes:   p.SourceMaxBytes,
		uploadURLTTL:     p.UploadURLTTL,
		pasteMaxChars:    p.PasteMaxChars,
		pasteInlineBytes: p.PasteInlineBytes,
		allowedMIMEs:     p.AllowedMIMEs,
		embeddingProfile: p.EmbeddingProfile,
		workExchange:     p.WorkExchange,
		ingestRoutingKey: p.IngestRoutingKey,
	}
}

func (s *Service) ReserveUpload(ctx context.Context, userID, workspaceID, idemKey uuid.UUID, reqHash, path string, req ReserveUploadRequest) (*UploadReservedResponse, error) {
	mimeType, contentType, ext, filename, err := s.validateUploadMeta(req.Filename, req.MimeType, req.SizeBytes, req.ChecksumSHA256)
	if err != nil {
		return nil, err
	}

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, fmt.Errorf("begin reserve upload tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	if _, err := qtx.CheckOwnedWorkspace(ctx, repository.CheckOwnedWorkspaceParams{ID: workspaceID, UserID: userID}); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, fmt.Errorf("check workspace: %w", err)
	}

	if err := service.LockIdempotencyKey(ctx, tx, userID, "POST", path, idemKey); err != nil {
		return nil, err
	}
	if existing, err := service.GetIdempotency(ctx, tx, userID, "POST", path, idemKey, reqHash); err == nil {
		var ref sourceIdempotencyRef
		if err := json.Unmarshal(existing.ResourceRefs, &ref); err != nil {
			return nil, err
		}
		ver, err := qtx.GetOwnedSourceVersion(ctx, repository.GetOwnedSourceVersionParams{
			SourceID: ref.SourceID,
			Version:  ref.Version,
			UserID:   userID,
		})
		if err != nil {
			return nil, ErrNotFound
		}
		if err := tx.Commit(ctx); err != nil {
			return nil, err
		}
		if ver.ObjectKey == nil || ver.MimeType == nil || ver.ContentHash == nil {
			return nil, ErrVersionSuperseded
		}
		upload, err := s.storage.PresignPutObject(ctx, *ver.ObjectKey, *ver.MimeType, *ver.ContentHash, s.uploadURLTTL)
		if err != nil {
			return nil, ErrStorageUnavail
		}
		return &UploadReservedResponse{
			SourceID:     ver.SourceID,
			Version:      ver.Version,
			TargetStatus: ver.Status,
			Upload:       upload,
		}, nil
	} else if !errors.Is(err, service.ErrIdempotencyNotFound) {
		return nil, err
	}

	sourceID := uuid.New()
	title := defaultTitleFromFilename(filename)
	objectKey := fmt.Sprintf("sources/%s/%s/v1/%s%s", workspaceID, sourceID, uuid.NewString(), ext)

	if _, err := qtx.InsertSource(ctx, repository.InsertSourceParams{
		ID:          sourceID,
		WorkspaceID: workspaceID,
		Title:       title,
	}); err != nil {
		return nil, fmt.Errorf("insert source: %w", err)
	}
	ver, err := qtx.InsertUploadSourceVersion(ctx, repository.InsertUploadSourceVersionParams{
		WorkspaceID:      workspaceID,
		SourceID:         sourceID,
		Version:          1,
		OriginalFilename: &filename,
		ObjectKey:        &objectKey,
		ContentType:      &contentType,
		MimeType:         &mimeType,
		Extension:        &ext,
		SizeBytes:        &req.SizeBytes,
		ContentHash:      strPtr(strings.TrimSpace(req.ChecksumSHA256)),
		EmbeddingProfile: s.embeddingProfile,
	})
	if err != nil {
		return nil, fmt.Errorf("insert source version: %w", err)
	}
	if err := service.SaveIdempotency(ctx, tx, userID, "POST", path, idemKey, reqHash, sourceIdempotencyRef{
		SourceID: sourceID,
		Version:  1,
	}); err != nil {
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, fmt.Errorf("commit reserve upload tx: %w", err)
	}

	upload, err := s.storage.PresignPutObject(ctx, objectKey, mimeType, strings.TrimSpace(req.ChecksumSHA256), s.uploadURLTTL)
	if err != nil {
		return nil, ErrStorageUnavail
	}
	return &UploadReservedResponse{
		SourceID:     sourceID,
		Version:      ver.Version,
		TargetStatus: ver.Status,
		Upload:       upload,
	}, nil
}

func (s *Service) CompleteUpload(ctx context.Context, userID, sourceID uuid.UUID, version int32, traceID string) (res *SourceQueuedResponse, alreadyAccepted bool, err error) {
	if version <= 0 {
		return nil, false, ErrNotFound
	}

	// Step 1: Read current state outside DB locks.
	ver, err := s.q.GetOwnedSourceVersion(ctx, repository.GetOwnedSourceVersionParams{
		SourceID: sourceID,
		Version:  version,
		UserID:   userID,
	})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, false, ErrNotFound
		}
		return nil, false, fmt.Errorf("get source version: %w", err)
	}
	if ver.JobID != nil {
		return &SourceQueuedResponse{
			SourceID:     ver.SourceID,
			Version:      ver.Version,
			JobID:        *ver.JobID,
			TargetStatus: ver.Status,
		}, true, nil
	}
	if ver.Status != "pending_upload" || ver.Version != ver.TargetVersion {
		return nil, false, ErrVersionSuperseded
	}
	if ver.ObjectKey == nil || ver.SizeBytes == nil || ver.MimeType == nil || ver.ContentHash == nil {
		return nil, false, ErrUploadMismatch
	}

	// Step 2: Verify stored bytes in S3 outside locks.
	meta, err := s.storage.HeadObject(ctx, *ver.ObjectKey)
	if err != nil {
		if errors.Is(err, s3.ErrObjectNotFound) {
			return nil, false, ErrUploadNotFound
		}
		return nil, false, ErrStorageUnavail
	}
	if meta.SizeBytes != *ver.SizeBytes {
		return nil, false, ErrUploadMismatch
	}
	if strings.ToLower(strings.TrimSpace(meta.ContentType)) != strings.ToLower(strings.TrimSpace(*ver.MimeType)) {
		return nil, false, ErrUploadMismatch
	}
	if meta.ChecksumSHA256 != "" && meta.ChecksumSHA256 != *ver.ContentHash {
		return nil, false, ErrUploadMismatch
	}
	var objVersion *string
	if meta.VersionID != "" {
		v := meta.VersionID
		objVersion = &v
	}

	// Step 3: Lock source, recheck state, commit version queued + job + outbox atomically.
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, false, fmt.Errorf("begin complete tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	src, err := qtx.GetOwnedSourceForUpdate(ctx, repository.GetOwnedSourceForUpdateParams{
		ID:     sourceID,
		UserID: userID,
	})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, false, ErrNotFound
		}
		return nil, false, fmt.Errorf("lock source: %w", err)
	}

	lockedVer, err := qtx.GetOwnedSourceVersion(ctx, repository.GetOwnedSourceVersionParams{
		SourceID: sourceID,
		Version:  version,
		UserID:   userID,
	})
	if err != nil {
		return nil, false, ErrNotFound
	}
	if lockedVer.JobID != nil {
		if err := tx.Commit(ctx); err != nil {
			return nil, false, err
		}
		return &SourceQueuedResponse{
			SourceID:     lockedVer.SourceID,
			Version:      lockedVer.Version,
			JobID:        *lockedVer.JobID,
			TargetStatus: lockedVer.Status,
		}, true, nil
	}
	if lockedVer.Status != "pending_upload" || lockedVer.Version != src.TargetVersion {
		return nil, false, ErrVersionSuperseded
	}

	if err := qtx.MarkSourceVersionQueued(ctx, repository.MarkSourceVersionQueuedParams{
		ID:            lockedVer.ID,
		ObjectVersion: objVersion,
	}); err != nil {
		return nil, false, fmt.Errorf("mark version queued: %w", err)
	}

	jobID, err := s.enqueueIngestionTx(ctx, qtx, lockedVer.WorkspaceID, lockedVer.SourceID, lockedVer.ID, lockedVer.Version, traceID)
	if err != nil {
		return nil, false, err
	}

	if err := tx.Commit(ctx); err != nil {
		return nil, false, fmt.Errorf("commit complete tx: %w", err)
	}
	return &SourceQueuedResponse{
		SourceID:     lockedVer.SourceID,
		Version:      lockedVer.Version,
		JobID:        jobID,
		TargetStatus: "queued",
	}, false, nil
}

func (s *Service) AddSource(ctx context.Context, userID, workspaceID, idemKey uuid.UUID, reqHash, path, traceID string, req AddSourceRequest) (*SourceQueuedResponse, error) {
	kind := strings.ToLower(strings.TrimSpace(req.InputKind))
	var cleanURL, cleanText, title string
	switch kind {
	case "url":
		u, err := validatePublicURL(req.URL)
		if err != nil {
			return nil, err
		}
		cleanURL = u
		if req.Title != nil && strings.TrimSpace(*req.Title) != "" {
			title = clampTitle(*req.Title)
		} else {
			parsed, _ := url.Parse(cleanURL)
			title = clampTitle(parsed.Hostname())
		}
	case "paste":
		t, err := s.validatePasteText(req.Text)
		if err != nil {
			return nil, err
		}
		cleanText = t
		if req.Title != nil && strings.TrimSpace(*req.Title) != "" {
			title = clampTitle(*req.Title)
		} else {
			title = "Pasted notes"
		}
	default:
		return nil, &ValidationError{Fields: []utils.FieldError{{Field: "input_kind", Reason: "Must be 'url' or 'paste'."}}}
	}

	// Pre-check ownership and idempotency before writing any large paste to S3.
	if _, err := s.q.CheckOwnedWorkspace(ctx, repository.CheckOwnedWorkspaceParams{ID: workspaceID, UserID: userID}); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, err
	}

	// Check idempotency replay quickly before any S3 upload.
	if replay, ok, err := s.checkReplayQueued(ctx, userID, "POST", path, idemKey, reqHash); err != nil {
		return nil, err
	} else if ok {
		return replay, nil
	}

	sourceID := uuid.New()
	var pasteInline *string
	var pasteObjKey, pasteObjVer, pasteHash *string
	var pasteSize *int64
	if kind == "paste" {
		rawBytes := []byte(cleanText)
		sz := int64(len(rawBytes))
		pasteSize = &sz
		sum := utils.SHA256Base64(rawBytes)
		pasteHash = &sum
		if len(rawBytes) <= s.pasteInlineBytes {
			pasteInline = &cleanText
		} else {
			key := fmt.Sprintf("sources/%s/%s/v1/%s.txt", workspaceID, sourceID, uuid.NewString())
			meta, err := s.storage.PutObject(ctx, key, "text/plain", sum, rawBytes)
			if err != nil {
				return nil, ErrStorageUnavail
			}
			pasteObjKey = &key
			if meta.VersionID != "" {
				v := meta.VersionID
				pasteObjVer = &v
			}
		}
	}

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, fmt.Errorf("begin add source tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	if err := service.LockIdempotencyKey(ctx, tx, userID, "POST", path, idemKey); err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, err
	}
	if existing, err := service.GetIdempotency(ctx, tx, userID, "POST", path, idemKey, reqHash); err == nil {
		s.cleanupPasteObject(pasteObjKey)
		var ref sourceIdempotencyRef
		if err := json.Unmarshal(existing.ResourceRefs, &ref); err != nil {
			return nil, err
		}
		ver, err := qtx.GetOwnedSourceVersion(ctx, repository.GetOwnedSourceVersionParams{
			SourceID: ref.SourceID,
			Version:  ref.Version,
			UserID:   userID,
		})
		if err != nil {
			return nil, ErrNotFound
		}
		if err := tx.Commit(ctx); err != nil {
			return nil, err
		}
		jobID := ref.JobID
		if ver.JobID != nil {
			jobID = *ver.JobID
		}
		return &SourceQueuedResponse{
			SourceID:     ver.SourceID,
			Version:      ver.Version,
			JobID:        jobID,
			TargetStatus: ver.Status,
		}, nil
	} else if !errors.Is(err, service.ErrIdempotencyNotFound) {
		s.cleanupPasteObject(pasteObjKey)
		return nil, err
	}

	if _, err := qtx.InsertSource(ctx, repository.InsertSourceParams{
		ID:          sourceID,
		WorkspaceID: workspaceID,
		Title:       title,
	}); err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, fmt.Errorf("insert source: %w", err)
	}

	var verID uuid.UUID
	if kind == "url" {
		v, err := qtx.InsertURLSourceVersion(ctx, repository.InsertURLSourceVersionParams{
			WorkspaceID:      workspaceID,
			SourceID:         sourceID,
			Version:          1,
			OriginalUrl:      &cleanURL,
			EmbeddingProfile: s.embeddingProfile,
		})
		if err != nil {
			return nil, fmt.Errorf("insert url version: %w", err)
		}
		verID = v.ID
	} else {
		v, err := qtx.InsertPasteSourceVersion(ctx, repository.InsertPasteSourceVersionParams{
			WorkspaceID:      workspaceID,
			SourceID:         sourceID,
			Version:          1,
			InlineText:       pasteInline,
			ObjectKey:        pasteObjKey,
			ObjectVersion:    pasteObjVer,
			SizeBytes:        pasteSize,
			ContentHash:      pasteHash,
			EmbeddingProfile: s.embeddingProfile,
		})
		if err != nil {
			s.cleanupPasteObject(pasteObjKey)
			return nil, fmt.Errorf("insert paste version: %w", err)
		}
		verID = v.ID
	}

	jobID, err := s.enqueueIngestionTx(ctx, qtx, workspaceID, sourceID, verID, 1, traceID)
	if err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, err
	}

	if err := service.SaveIdempotency(ctx, tx, userID, "POST", path, idemKey, reqHash, sourceIdempotencyRef{
		SourceID: sourceID,
		Version:  1,
		JobID:    jobID,
	}); err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, fmt.Errorf("commit add source tx: %w", err)
	}

	return &SourceQueuedResponse{
		SourceID:     sourceID,
		Version:      1,
		JobID:        jobID,
		TargetStatus: "queued",
	}, nil
}

func (s *Service) ReplaceVersion(ctx context.Context, userID, sourceID, idemKey uuid.UUID, reqHash, path, traceID string, req ReplaceVersionRequest) (uploadResp *UploadReservedResponse, queuedResp *SourceQueuedResponse, err error) {
	kind := strings.ToLower(strings.TrimSpace(req.InputKind))
	if kind != "upload" && kind != "url" && kind != "paste" {
		return nil, nil, &ValidationError{Fields: []utils.FieldError{{Field: "input_kind", Reason: "Must be 'upload', 'url', or 'paste'."}}}
	}

	var mimeType, contentType, ext, filename, checksum, cleanURL, cleanText string
	var sizeBytes int64
	switch kind {
	case "upload":
		if req.Filename == nil || req.MimeType == nil || req.SizeBytes == nil || req.ChecksumSHA256 == nil {
			return nil, nil, &ValidationError{Fields: []utils.FieldError{{Field: "upload", Reason: "filename, mime_type, size_bytes, and checksum_sha256 are required."}}}
		}
		mimeType, contentType, ext, filename, err = s.validateUploadMeta(*req.Filename, *req.MimeType, *req.SizeBytes, *req.ChecksumSHA256)
		if err != nil {
			return nil, nil, err
		}
		sizeBytes = *req.SizeBytes
		checksum = strings.TrimSpace(*req.ChecksumSHA256)
	case "url":
		cleanURL, err = validatePublicURL(req.URL)
		if err != nil {
			return nil, nil, err
		}
	case "paste":
		cleanText, err = s.validatePasteText(req.Text)
		if err != nil {
			return nil, nil, err
		}
	}

	// Verify ownership & idempotency replay before locking / S3 write.
	var pasteInline *string
	var pasteObjKey, pasteObjVer, pasteHash *string
	var pasteSize *int64

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, nil, fmt.Errorf("begin replace version tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	src, err := qtx.GetOwnedSourceForUpdate(ctx, repository.GetOwnedSourceForUpdateParams{ID: sourceID, UserID: userID})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, nil, ErrNotFound
		}
		return nil, nil, fmt.Errorf("lock source: %w", err)
	}

	if err := service.LockIdempotencyKey(ctx, tx, userID, "POST", path, idemKey); err != nil {
		return nil, nil, err
	}
	if existing, err := service.GetIdempotency(ctx, tx, userID, "POST", path, idemKey, reqHash); err == nil {
		var ref sourceIdempotencyRef
		if err := json.Unmarshal(existing.ResourceRefs, &ref); err != nil {
			return nil, nil, err
		}
		ver, err := qtx.GetOwnedSourceVersion(ctx, repository.GetOwnedSourceVersionParams{
			SourceID: ref.SourceID,
			Version:  ref.Version,
			UserID:   userID,
		})
		if err != nil {
			return nil, nil, ErrNotFound
		}
		if err := tx.Commit(ctx); err != nil {
			return nil, nil, err
		}
		if kind == "upload" && ver.ObjectKey != nil && ver.MimeType != nil && ver.ContentHash != nil {
			up, err := s.storage.PresignPutObject(ctx, *ver.ObjectKey, *ver.MimeType, *ver.ContentHash, s.uploadURLTTL)
			if err != nil {
				return nil, nil, ErrStorageUnavail
			}
			return &UploadReservedResponse{SourceID: ver.SourceID, Version: ver.Version, TargetStatus: ver.Status, Upload: up}, nil, nil
		}
		jobID := ref.JobID
		if ver.JobID != nil {
			jobID = *ver.JobID
		}
		return nil, &SourceQueuedResponse{SourceID: ver.SourceID, Version: ver.Version, JobID: jobID, TargetStatus: ver.Status}, nil
	} else if !errors.Is(err, service.ErrIdempotencyNotFound) {
		return nil, nil, err
	}

	nextVersion := src.TargetVersion + 1

	if kind == "paste" {
		rawBytes := []byte(cleanText)
		sz := int64(len(rawBytes))
		pasteSize = &sz
		sum := utils.SHA256Base64(rawBytes)
		pasteHash = &sum
		if len(rawBytes) <= s.pasteInlineBytes {
			pasteInline = &cleanText
		} else {
			key := fmt.Sprintf("sources/%s/%s/v%d/%s.txt", src.WorkspaceID, sourceID, nextVersion, uuid.NewString())
			meta, err := s.storage.PutObject(ctx, key, "text/plain", sum, rawBytes)
			if err != nil {
				return nil, nil, ErrStorageUnavail
			}
			pasteObjKey = &key
			if meta.VersionID != "" {
				v := meta.VersionID
				pasteObjVer = &v
			}
		}
	}

	if kind == "upload" {
		objectKey := fmt.Sprintf("sources/%s/%s/v%d/%s%s", src.WorkspaceID, sourceID, nextVersion, uuid.NewString(), ext)
		ver, err := qtx.InsertUploadSourceVersion(ctx, repository.InsertUploadSourceVersionParams{
			WorkspaceID:      src.WorkspaceID,
			SourceID:         sourceID,
			Version:          nextVersion,
			OriginalFilename: &filename,
			ObjectKey:        &objectKey,
			ContentType:      &contentType,
			MimeType:         &mimeType,
			Extension:        &ext,
			SizeBytes:        &sizeBytes,
			ContentHash:      &checksum,
			EmbeddingProfile: s.embeddingProfile,
		})
		if err != nil {
			return nil, nil, fmt.Errorf("insert replacement upload version: %w", err)
		}
		if err := qtx.UpdateSourceTargetVersion(ctx, repository.UpdateSourceTargetVersionParams{
			ID:            sourceID,
			TargetVersion: nextVersion,
		}); err != nil {
			return nil, nil, fmt.Errorf("advance target version: %w", err)
		}
		if err := service.SaveIdempotency(ctx, tx, userID, "POST", path, idemKey, reqHash, sourceIdempotencyRef{
			SourceID: sourceID,
			Version:  nextVersion,
		}); err != nil {
			return nil, nil, err
		}
		if err := tx.Commit(ctx); err != nil {
			return nil, nil, err
		}
		up, err := s.storage.PresignPutObject(ctx, objectKey, mimeType, checksum, s.uploadURLTTL)
		if err != nil {
			return nil, nil, ErrStorageUnavail
		}
		return &UploadReservedResponse{SourceID: sourceID, Version: ver.Version, TargetStatus: ver.Status, Upload: up}, nil, nil
	}

	var verID uuid.UUID
	if kind == "url" {
		v, err := qtx.InsertURLSourceVersion(ctx, repository.InsertURLSourceVersionParams{
			WorkspaceID:      src.WorkspaceID,
			SourceID:         sourceID,
			Version:          nextVersion,
			OriginalUrl:      &cleanURL,
			EmbeddingProfile: s.embeddingProfile,
		})
		if err != nil {
			return nil, nil, err
		}
		verID = v.ID
	} else {
		v, err := qtx.InsertPasteSourceVersion(ctx, repository.InsertPasteSourceVersionParams{
			WorkspaceID:      src.WorkspaceID,
			SourceID:         sourceID,
			Version:          nextVersion,
			InlineText:       pasteInline,
			ObjectKey:        pasteObjKey,
			ObjectVersion:    pasteObjVer,
			SizeBytes:        pasteSize,
			ContentHash:      pasteHash,
			EmbeddingProfile: s.embeddingProfile,
		})
		if err != nil {
			s.cleanupPasteObject(pasteObjKey)
			return nil, nil, err
		}
		verID = v.ID
	}
	if err := qtx.UpdateSourceTargetVersion(ctx, repository.UpdateSourceTargetVersionParams{
		ID:            sourceID,
		TargetVersion: nextVersion,
	}); err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, nil, err
	}
	jobID, err := s.enqueueIngestionTx(ctx, qtx, src.WorkspaceID, sourceID, verID, nextVersion, traceID)
	if err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, nil, err
	}
	if err := service.SaveIdempotency(ctx, tx, userID, "POST", path, idemKey, reqHash, sourceIdempotencyRef{
		SourceID: sourceID,
		Version:  nextVersion,
		JobID:    jobID,
	}); err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		s.cleanupPasteObject(pasteObjKey)
		return nil, nil, err
	}
	return nil, &SourceQueuedResponse{SourceID: sourceID, Version: nextVersion, JobID: jobID, TargetStatus: "queued"}, nil
}

func (s *Service) List(ctx context.Context, userID, workspaceID uuid.UUID, limit int, cursor string) (utils.ListData[SourceCatalogResponse], error) {
	if _, err := s.q.CheckOwnedWorkspace(ctx, repository.CheckOwnedWorkspaceParams{ID: workspaceID, UserID: userID}); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return utils.ListData[SourceCatalogResponse]{}, ErrNotFound
		}
		return utils.ListData[SourceCatalogResponse]{}, err
	}

	type itemWithTime struct {
		resp      SourceCatalogResponse
		createdAt time.Time
	}
	var list []itemWithTime
	fetchLimit := int32(limit + 1)
	filter := workspaceID.String()

	if cursor == "" {
		rows, err := s.q.ListSourceCatalogFirst(ctx, repository.ListSourceCatalogFirstParams{
			WorkspaceID: workspaceID,
			UserID:      userID,
			Limit:       fetchLimit,
		})
		if err != nil {
			return utils.ListData[SourceCatalogResponse]{}, err
		}
		for _, r := range rows {
			list = append(list, itemWithTime{
				resp: SourceCatalogResponse{
					WorkspaceID:        r.WorkspaceID,
					SourceID:           r.SourceID,
					Title:              r.Title,
					InputKind:          r.InputKind,
					ContentType:        r.ContentType,
					TargetVersion:      r.TargetVersion,
					TargetStatus:       r.TargetStatus,
					ActiveVersion:      r.ActiveVersion,
					IsSearchable:       r.IsSearchable,
					LatestIsSearchable: r.LatestIsSearchable,
					Stage:              r.Stage,
					JobStatus:          r.JobStatus,
					ErrorCode:          r.ErrorCode,
				},
				createdAt: r.CreatedAt,
			})
		}
	} else {
		cp, err := utils.DecodeCursor(s.cursorSecret, cursor, userID, cursorCollection, filter)
		if err != nil {
			return utils.ListData[SourceCatalogResponse]{}, err
		}
		rows, err := s.q.ListSourceCatalogAfter(ctx, repository.ListSourceCatalogAfterParams{
			WorkspaceID: workspaceID,
			UserID:      userID,
			CreatedAt:   cp.Timestamp,
			SourceID:    cp.ID,
			PageLimit:   fetchLimit,
		})
		if err != nil {
			return utils.ListData[SourceCatalogResponse]{}, err
		}
		for _, r := range rows {
			list = append(list, itemWithTime{
				resp: SourceCatalogResponse{
					WorkspaceID:        r.WorkspaceID,
					SourceID:           r.SourceID,
					Title:              r.Title,
					InputKind:          r.InputKind,
					ContentType:        r.ContentType,
					TargetVersion:      r.TargetVersion,
					TargetStatus:       r.TargetStatus,
					ActiveVersion:      r.ActiveVersion,
					IsSearchable:       r.IsSearchable,
					LatestIsSearchable: r.LatestIsSearchable,
					Stage:              r.Stage,
					JobStatus:          r.JobStatus,
					ErrorCode:          r.ErrorCode,
				},
				createdAt: r.CreatedAt,
			})
		}
	}

	var nextCursor *string
	if len(list) > limit {
		list = list[:limit]
		last := list[limit-1]
		tok := utils.EncodeCursor(s.cursorSecret, utils.CursorPayload{
			OwnerID:    userID,
			Collection: cursorCollection,
			Filter:     filter,
			Timestamp:  last.createdAt,
			ID:         last.resp.SourceID,
		})
		nextCursor = &tok
	}
	items := make([]SourceCatalogResponse, len(list))
	for i, it := range list {
		items[i] = it.resp
	}
	return utils.NewList(items, nextCursor), nil
}

func (s *Service) Get(ctx context.Context, userID, sourceID uuid.UUID) (*SourceCatalogResponse, error) {
	r, err := s.q.GetSourceCatalogItem(ctx, repository.GetSourceCatalogItemParams{SourceID: sourceID, UserID: userID})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, err
	}
	return &SourceCatalogResponse{
		WorkspaceID:        r.WorkspaceID,
		SourceID:           r.SourceID,
		Title:              r.Title,
		InputKind:          r.InputKind,
		ContentType:        r.ContentType,
		TargetVersion:      r.TargetVersion,
		TargetStatus:       r.TargetStatus,
		ActiveVersion:      r.ActiveVersion,
		IsSearchable:       r.IsSearchable,
		LatestIsSearchable: r.LatestIsSearchable,
		Stage:              r.Stage,
		JobStatus:          r.JobStatus,
		ErrorCode:          r.ErrorCode,
	}, nil
}

func (s *Service) Rename(ctx context.Context, userID, sourceID uuid.UUID, title string) (*SourceCatalogResponse, error) {
	t := strings.TrimSpace(title)
	if n := utf8.RuneCountInString(t); n < 1 || n > maxTitleRunes {
		return nil, &ValidationError{Fields: []utils.FieldError{{Field: "title", Reason: "Title must be 1 to 120 characters."}}}
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	if _, err := qtx.GetOwnedSourceForUpdate(ctx, repository.GetOwnedSourceForUpdateParams{ID: sourceID, UserID: userID}); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, err
	}
	if err := qtx.UpdateSourceTitle(ctx, repository.UpdateSourceTitleParams{ID: sourceID, Title: t}); err != nil {
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, err
	}
	return s.Get(ctx, userID, sourceID)
}

func (s *Service) Delete(ctx context.Context, userID, sourceID uuid.UUID) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	src, err := qtx.GetOwnedSourceForUpdate(ctx, repository.GetOwnedSourceForUpdateParams{ID: sourceID, UserID: userID})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return ErrNotFound
		}
		return err
	}
	if err := qtx.CancelSourceJobs(ctx, repository.CancelSourceJobsParams{SourceID: sourceID, WorkspaceID: src.WorkspaceID}); err != nil {
		return err
	}
	if err := qtx.CancelSourceVersions(ctx, repository.CancelSourceVersionsParams{SourceID: sourceID, WorkspaceID: src.WorkspaceID}); err != nil {
		return err
	}
	if err := qtx.SoftDeleteSource(ctx, repository.SoftDeleteSourceParams{ID: sourceID, WorkspaceID: src.WorkspaceID}); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func (s *Service) enqueueIngestionTx(ctx context.Context, qtx *repository.Queries, workspaceID, sourceID, sourceVersionID uuid.UUID, version int32, traceID string) (uuid.UUID, error) {
	eventID := uuid.New()
	corrID, err := uuid.Parse(traceID)
	if err != nil || corrID == uuid.Nil {
		corrID = uuid.New()
	}
	job, err := qtx.InsertIngestionJob(ctx, repository.InsertIngestionJobParams{
		WorkspaceID:     workspaceID,
		SourceVersionID: sourceVersionID,
		LastEventID:     &eventID,
	})
	if err != nil {
		return uuid.Nil, fmt.Errorf("insert ingestion job: %w", err)
	}
	payload, err := json.Marshal(ingestionEventPayload{
		Type:        "source.ingestion.v1",
		EventID:     eventID,
		JobID:       job.ID,
		WorkspaceID: workspaceID,
		SourceID:    sourceID,
		Version:     version,
		Attempt:     1,
		OccurredAt:  time.Now().UTC().Format(time.RFC3339),
		TraceID:     corrID.String(),
	})
	if err != nil {
		return uuid.Nil, err
	}
	dedupKey := fmt.Sprintf("source.ingestion.v1:%s:1", job.ID)
	if err := qtx.InsertOutboxEvent(ctx, repository.InsertOutboxEventParams{
		ID:               eventID,
		EventType:        "source.ingestion.v1",
		AggregateID:      job.ID,
		CorrelationID:    corrID,
		DeduplicationKey: dedupKey,
		ExchangeName:     s.workExchange,
		RoutingKey:       s.ingestRoutingKey,
		Payload:          payload,
	}); err != nil {
		return uuid.Nil, fmt.Errorf("insert outbox event: %w", err)
	}
	return job.ID, nil
}

func (s *Service) checkReplayQueued(ctx context.Context, userID uuid.UUID, method, path string, idemKey uuid.UUID, reqHash string) (*SourceQueuedResponse, bool, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, false, err
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	existing, err := service.GetIdempotency(ctx, tx, userID, method, path, idemKey, reqHash)
	if errors.Is(err, service.ErrIdempotencyNotFound) {
		return nil, false, nil
	}
	if err != nil {
		return nil, false, err
	}
	var ref sourceIdempotencyRef
	if err := json.Unmarshal(existing.ResourceRefs, &ref); err != nil {
		return nil, false, err
	}
	ver, err := s.q.WithTx(tx).GetOwnedSourceVersion(ctx, repository.GetOwnedSourceVersionParams{
		SourceID: ref.SourceID,
		Version:  ref.Version,
		UserID:   userID,
	})
	if err != nil {
		return nil, false, ErrNotFound
	}
	_ = tx.Commit(ctx)
	jobID := ref.JobID
	if ver.JobID != nil {
		jobID = *ver.JobID
	}
	return &SourceQueuedResponse{SourceID: ver.SourceID, Version: ver.Version, JobID: jobID, TargetStatus: ver.Status}, true, nil
}

func (s *Service) validateUploadMeta(rawName, rawMime string, sizeBytes int64, checksum string) (mimeType, contentType, ext, filename string, err error) {
	mimeType = strings.ToLower(strings.TrimSpace(rawMime))
	if _, allowed := s.allowedMIMEs[mimeType]; !allowed {
		return "", "", "", "", ErrUnsupportedType
	}
	var ok bool
	contentType, ext, ok = utils.ClassifySourceMIME(mimeType)
	if !ok {
		return "", "", "", "", ErrUnsupportedType
	}
	if sizeBytes <= 0 {
		return "", "", "", "", &ValidationError{Fields: []utils.FieldError{{Field: "size_bytes", Reason: "Must be greater than zero."}}}
	}
	if sizeBytes > s.sourceMaxBytes {
		return "", "", "", "", ErrTooLarge
	}
	if !utils.IsValidSHA256Base64(checksum) {
		return "", "", "", "", &ValidationError{Fields: []utils.FieldError{{Field: "checksum_sha256", Reason: "Must be valid Base64 SHA-256 digest."}}}
	}
	filename = utils.SafeFilename(rawName)
	return mimeType, contentType, ext, filename, nil
}

func validatePublicURL(raw *string) (string, error) {
	if raw == nil {
		return "", ErrInvalidURL
	}
	s := strings.TrimSpace(*raw)
	u, err := url.Parse(s)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		return "", ErrInvalidURL
	}
	return s, nil
}

func (s *Service) validatePasteText(raw *string) (string, error) {
	if raw == nil || strings.TrimSpace(*raw) == "" {
		return "", ErrInvalidText
	}
	if utf8.RuneCountInString(*raw) > s.pasteMaxChars {
		return "", ErrTooLarge
	}
	return *raw, nil
}

func (s *Service) cleanupPasteObject(key *string) {
	if key == nil || *key == "" {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	_ = s.storage.DeleteObject(ctx, *key)
}

func defaultTitleFromFilename(name string) string {
	return clampTitle(name)
}

func clampTitle(s string) string {
	t := strings.TrimSpace(s)
	if t == "" {
		return "Untitled source"
	}
	r := []rune(t)
	if len(r) > maxTitleRunes {
		return string(r[:maxTitleRunes])
	}
	return t
}

func strPtr(s string) *string { return &s }
