package usage

import (
	"context"
	"errors"
	"time"

	"desk/internal/modules/usage/repository"
	"desk/internal/utils"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const cursorCollection = "usage_events"

type Service struct {
	pool         *pgxpool.Pool
	q            *repository.Queries
	cursorSecret []byte
}

func NewService(pool *pgxpool.Pool, cursorSecret []byte) *Service {
	return &Service{pool: pool, q: repository.New(pool), cursorSecret: cursorSecret}
}

func (s *Service) GetSummary(ctx context.Context, userID uuid.UUID) (*UsageSummaryResponse, error) {
	row, err := s.q.GetUsageSummary(ctx, userID)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNoEntitlement
		}
		return nil, err
	}
	var exp *time.Time
	if row.ExpiresAt != nil {
		u := row.ExpiresAt.UTC()
		exp = &u
	}
	return &UsageSummaryResponse{
		PlanCode:              row.PlanCode,
		PlanName:              row.PlanName,
		AccessMode:            row.AccessMode,
		VoiceLimitSeconds:     row.VoiceLimitSeconds,
		VoiceUsedSeconds:      row.VoiceUsedSeconds,
		ActiveDurationSeconds: row.ActiveDurationSeconds,
		RemainingSeconds:      row.RemainingSeconds,
		ActiveSessionID:       row.ActiveSessionID,
		ExpiresAt:             exp,
	}, nil
}

func (s *Service) ListEvents(ctx context.Context, userID uuid.UUID, workspaceID, sessionID *uuid.UUID, limit int, cursor string) (utils.ListData[UsageEventItem], error) {
	if workspaceID != nil {
		if _, err := s.q.CheckOwnedWorkspace(ctx, repository.CheckOwnedWorkspaceParams{ID: *workspaceID, UserID: userID}); err != nil {
			if errors.Is(err, pgx.ErrNoRows) {
				return utils.ListData[UsageEventItem]{}, ErrNotFound
			}
			return utils.ListData[UsageEventItem]{}, err
		}
	}
	if sessionID != nil {
		sess, err := s.q.CheckOwnedSession(ctx, repository.CheckOwnedSessionParams{ID: *sessionID, UserID: userID})
		if err != nil {
			if errors.Is(err, pgx.ErrNoRows) {
				return utils.ListData[UsageEventItem]{}, ErrNotFound
			}
			return utils.ListData[UsageEventItem]{}, err
		}
		if workspaceID != nil && sess.WorkspaceID != *workspaceID {
			return utils.ListData[UsageEventItem]{}, ErrNotFound
		}
	}

	filter := ""
	if workspaceID != nil {
		filter += "w=" + workspaceID.String()
	}
	if sessionID != nil {
		filter += ";s=" + sessionID.String()
	}

	type rowWithID struct {
		id   uuid.UUID
		item UsageEventItem
	}
	var rows []rowWithID
	fetchLimit := int32(limit + 1)

	if cursor == "" {
		res, err := s.q.ListUsageEventsFirst(ctx, repository.ListUsageEventsFirstParams{
			UserID:      userID,
			WorkspaceID: workspaceID,
			SessionID:   sessionID,
			Limit:       fetchLimit,
		})
		if err != nil {
			return utils.ListData[UsageEventItem]{}, err
		}
		for _, r := range res {
			rows = append(rows, rowWithID{
				id: r.ID,
				item: UsageEventItem{
					WorkspaceID: r.WorkspaceID,
					SessionID:   r.SessionID,
					UsageType:   r.UsageType,
					Quantity:    r.Quantity,
					Unit:        r.Unit,
					OccurredAt:  r.OccurredAt.UTC(),
				},
			})
		}
	} else {
		cp, err := utils.DecodeCursor(s.cursorSecret, cursor, userID, cursorCollection, filter)
		if err != nil {
			return utils.ListData[UsageEventItem]{}, err
		}
		res, err := s.q.ListUsageEventsAfter(ctx, repository.ListUsageEventsAfterParams{
			UserID:      userID,
			WorkspaceID: workspaceID,
			SessionID:   sessionID,
			OccurredAt:  cp.Timestamp,
			ID:          cp.ID,
			PageLimit:   fetchLimit,
		})
		if err != nil {
			return utils.ListData[UsageEventItem]{}, err
		}
		for _, r := range res {
			rows = append(rows, rowWithID{
				id: r.ID,
				item: UsageEventItem{
					WorkspaceID: r.WorkspaceID,
					SessionID:   r.SessionID,
					UsageType:   r.UsageType,
					Quantity:    r.Quantity,
					Unit:        r.Unit,
					OccurredAt:  r.OccurredAt.UTC(),
				},
			})
		}
	}

	var nextCursor *string
	if len(rows) > limit {
		rows = rows[:limit]
		last := rows[limit-1]
		tok := utils.EncodeCursor(s.cursorSecret, utils.CursorPayload{
			OwnerID:    userID,
			Collection: cursorCollection,
			Filter:     filter,
			Timestamp:  last.item.OccurredAt,
			ID:         last.id,
		})
		nextCursor = &tok
	}
	items := make([]UsageEventItem, len(rows))
	for i, r := range rows {
		items[i] = r.item
	}
	return utils.NewList(items, nextCursor), nil
}
