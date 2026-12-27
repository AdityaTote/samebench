package workspaces

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode/utf8"

	"desk/internal/modules/workspaces/repository"
	"desk/internal/service"
	"desk/internal/utils"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	defaultTitle      = "Untitled workspace"
	cursorCollection  = "workspaces"
	maxTitleRunes     = 120
	maxObjectiveRunes = 2000
	maxInstrRunes     = 4000
)

type Service struct {
	pool         *pgxpool.Pool
	q            *repository.Queries
	cursorSecret []byte
}

func NewService(pool *pgxpool.Pool, cursorSecret []byte) *Service {
	return &Service{pool: pool, q: repository.New(pool), cursorSecret: cursorSecret}
}

func (s *Service) Create(ctx context.Context, userID, idemKey uuid.UUID, reqHash string, req CreateRequest) (*WorkspaceResponse, error) {
	title := defaultTitle
	var fields []utils.FieldError
	if req.Title.Set {
		if req.Title.Value == nil {
			fields = append(fields, utils.FieldError{Field: "title", Reason: "Title cannot be null."})
		} else {
			t, tf := validateTitle(*req.Title.Value)
			fields = append(fields, tf...)
			title = t
		}
	}
	obj, of := validateOptionalText("learning_objective", req.LearningObjective, maxObjectiveRunes)
	fields = append(fields, of...)
	instr, inf := validateOptionalText("custom_instructions", req.CustomInstructions, maxInstrRunes)
	fields = append(fields, inf...)
	if len(fields) > 0 {
		return nil, &ValidationError{Fields: fields}
	}

	const method = "POST"
	const path = "/api/v1/workspaces"

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, fmt.Errorf("begin workspace create tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	if err := service.LockIdempotencyKey(ctx, tx, userID, method, path, idemKey); err != nil {
		return nil, err
	}
	existing, err := service.GetIdempotency(ctx, tx, userID, method, path, idemKey, reqHash)
	if err == nil {
		var ref workspaceIdempotencyRef
		if err := json.Unmarshal(existing.ResourceRefs, &ref); err != nil {
			return nil, fmt.Errorf("decode workspace idempotency ref: %w", err)
		}
		if err := tx.Commit(ctx); err != nil {
			return nil, err
		}
		return s.Get(ctx, userID, ref.WorkspaceID)
	}
	if !errors.Is(err, service.ErrIdempotencyNotFound) {
		return nil, err
	}

	row, err := qtx.CreateWorkspace(ctx, repository.CreateWorkspaceParams{
		UserID:             userID,
		Title:              title,
		LearningObjective:  obj,
		CustomInstructions: instr,
	})
	if err != nil {
		return nil, fmt.Errorf("create workspace: %w", err)
	}
	if err := service.SaveIdempotency(ctx, tx, userID, method, path, idemKey, reqHash, workspaceIdempotencyRef{WorkspaceID: row.ID}); err != nil {
		return nil, err
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, fmt.Errorf("commit workspace create tx: %w", err)
	}
	return mapRow(row.ID, row.Title, row.LearningObjective, row.CustomInstructions, row.CreatedAt, row.UpdatedAt), nil
}

func (s *Service) List(ctx context.Context, userID uuid.UUID, limit int, cursor string) (utils.ListData[WorkspaceResponse], error) {
	fetchLimit := int32(limit + 1)
	var items []WorkspaceResponse

	if cursor == "" {
		rows, err := s.q.ListWorkspacesFirst(ctx, repository.ListWorkspacesFirstParams{
			UserID: userID,
			Limit:  fetchLimit,
		})
		if err != nil {
			return utils.ListData[WorkspaceResponse]{}, fmt.Errorf("list workspaces: %w", err)
		}
		for _, row := range rows {
			items = append(items, *mapRow(row.ID, row.Title, row.LearningObjective, row.CustomInstructions, row.CreatedAt, row.UpdatedAt))
		}
	} else {
		cp, err := utils.DecodeCursor(s.cursorSecret, cursor, userID, cursorCollection, "")
		if err != nil {
			return utils.ListData[WorkspaceResponse]{}, err
		}
		rows, err := s.q.ListWorkspacesAfter(ctx, repository.ListWorkspacesAfterParams{
			UserID:    userID,
			UpdatedAt: cp.Timestamp,
			ID:        cp.ID,
			PageLimit: fetchLimit,
		})
		if err != nil {
			return utils.ListData[WorkspaceResponse]{}, fmt.Errorf("list workspaces after cursor: %w", err)
		}
		for _, row := range rows {
			items = append(items, *mapRow(row.ID, row.Title, row.LearningObjective, row.CustomInstructions, row.CreatedAt, row.UpdatedAt))
		}
	}

	var nextCursor *string
	if len(items) > limit {
		items = items[:limit]
		last := items[limit-1]
		tok := utils.EncodeCursor(s.cursorSecret, utils.CursorPayload{
			OwnerID:    userID,
			Collection: cursorCollection,
			Timestamp:  last.UpdatedAt,
			ID:         last.WorkspaceID,
		})
		nextCursor = &tok
	}
	return utils.NewList(items, nextCursor), nil
}

func (s *Service) Get(ctx context.Context, userID, workspaceID uuid.UUID) (*WorkspaceResponse, error) {
	row, err := s.q.GetWorkspace(ctx, repository.GetWorkspaceParams{ID: workspaceID, UserID: userID})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, fmt.Errorf("get workspace: %w", err)
	}
	return mapRow(row.ID, row.Title, row.LearningObjective, row.CustomInstructions, row.CreatedAt, row.UpdatedAt), nil
}

func (s *Service) Update(ctx context.Context, userID, workspaceID uuid.UUID, req PatchRequest) (*WorkspaceResponse, error) {
	if !req.Title.Set && !req.LearningObjective.Set && !req.CustomInstructions.Set {
		return nil, &ValidationError{Fields: []utils.FieldError{{Field: "body", Reason: "Provide at least one field to update."}}}
	}
	var fields []utils.FieldError
	var title string
	if req.Title.Set {
		if req.Title.Value == nil {
			fields = append(fields, utils.FieldError{Field: "title", Reason: "Title cannot be null."})
		} else {
			t, tf := validateTitle(*req.Title.Value)
			fields = append(fields, tf...)
			title = t
		}
	}
	obj, of := validateOptionalText("learning_objective", req.LearningObjective, maxObjectiveRunes)
	fields = append(fields, of...)
	instr, inf := validateOptionalText("custom_instructions", req.CustomInstructions, maxInstrRunes)
	fields = append(fields, inf...)
	if len(fields) > 0 {
		return nil, &ValidationError{Fields: fields}
	}

	row, err := s.q.UpdateWorkspace(ctx, repository.UpdateWorkspaceParams{
		ID:                 workspaceID,
		UserID:             userID,
		Column3:            req.Title.Set,
		Title:              title,
		Column5:            req.LearningObjective.Set,
		LearningObjective:  obj,
		Column7:            req.CustomInstructions.Set,
		CustomInstructions: instr,
	})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, fmt.Errorf("update workspace: %w", err)
	}
	return mapRow(row.ID, row.Title, row.LearningObjective, row.CustomInstructions, row.CreatedAt, row.UpdatedAt), nil
}

func (s *Service) Delete(ctx context.Context, userID, workspaceID uuid.UUID) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return fmt.Errorf("begin delete workspace tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	if _, err := qtx.GetWorkspaceForUpdate(ctx, repository.GetWorkspaceForUpdateParams{
		ID:     workspaceID,
		UserID: userID,
	}); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return ErrNotFound
		}
		return fmt.Errorf("lock workspace: %w", err)
	}

	open, err := qtx.HasOpenSessionInWorkspace(ctx, repository.HasOpenSessionInWorkspaceParams{
		WorkspaceID: workspaceID,
		UserID:      userID,
	})
	if err != nil {
		return fmt.Errorf("check open sessions: %w", err)
	}
	if open {
		return ErrCallInProgress
	}

	if err := qtx.CancelWorkspaceIngestionJobs(ctx, workspaceID); err != nil {
		return fmt.Errorf("cancel workspace jobs: %w", err)
	}
	if err := qtx.CancelWorkspaceSourceVersions(ctx, workspaceID); err != nil {
		return fmt.Errorf("cancel workspace versions: %w", err)
	}
	if err := qtx.SoftDeleteWorkspaceSources(ctx, workspaceID); err != nil {
		return fmt.Errorf("soft delete workspace sources: %w", err)
	}
	if err := qtx.SoftDeleteWorkspace(ctx, repository.SoftDeleteWorkspaceParams{
		ID:     workspaceID,
		UserID: userID,
	}); err != nil {
		return fmt.Errorf("soft delete workspace: %w", err)
	}

	return tx.Commit(ctx)
}

func validateTitle(raw string) (string, []utils.FieldError) {
	t := strings.TrimSpace(raw)
	n := utf8.RuneCountInString(t)
	if n < 1 || n > maxTitleRunes {
		return "", []utils.FieldError{{Field: "title", Reason: "Title must be 1 to 120 characters."}}
	}
	return t, nil
}

func validateOptionalText(field string, p utils.OptionalStringPatch, maxRunes int) (*string, []utils.FieldError) {
	if !p.Set || p.Value == nil {
		return nil, nil
	}
	t := strings.TrimSpace(*p.Value)
	if t == "" {
		return nil, nil
	}
	if utf8.RuneCountInString(t) > maxRunes {
		return nil, []utils.FieldError{{Field: field, Reason: fmt.Sprintf("Must be at most %d characters.", maxRunes)}}
	}
	return &t, nil
}

func mapRow(id uuid.UUID, title string, obj, instr *string, createdAt, updatedAt time.Time) *WorkspaceResponse {
	return &WorkspaceResponse{
		WorkspaceID:        id,
		Title:              title,
		LearningObjective:  obj,
		CustomInstructions: instr,
		CreatedAt:          createdAt.UTC(),
		UpdatedAt:          updatedAt.UTC(),
	}
}
