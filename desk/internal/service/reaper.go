package service

import (
	"context"
	"errors"
	"log/slog"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// SetupReaper expires abandoned connecting sessions whose setup_expires_at has passed
// and that have no active peer lease. The call_plan trigger releases the account slot at zero cost.
type SetupReaper struct {
	pool     *pgxpool.Pool
	logger   *slog.Logger
	interval time.Duration
}

func NewSetupReaper(pool *pgxpool.Pool, logger *slog.Logger, interval time.Duration) *SetupReaper {
	if interval <= 0 {
		interval = 15 * time.Second
	}
	return &SetupReaper{
		pool:     pool,
		logger:   logger,
		interval: interval,
	}
}

func (s *SetupReaper) Run(ctx context.Context) {
	ticker := time.NewTicker(s.interval)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			count, err := s.ReapOnce(ctx)
			if err != nil && !errors.Is(err, context.Canceled) {
				s.logger.Warn("setup_reaper_error", "error", err.Error())
			} else if count > 0 {
				s.logger.Info("setup_reaper_expired", "count", count)
			}
		}
	}
}

func (s *SetupReaper) ReapOnce(ctx context.Context) (int64, error) {
	tag, err := s.pool.Exec(ctx, `
		UPDATE sessions
		SET status = 'failed',
		    ended_at = clock_timestamp(),
		    end_reason = 'setup_expired',
		    grant_id = NULL,
		    grant_expires_at = NULL,
		    grant_consumed_at = NULL,
		    lease_owner = NULL,
		    lease_until = NULL,
		    lease_generation = lease_generation + 1,
		    updated_at = clock_timestamp()
		WHERE status = 'connecting'
		  AND setup_expires_at <= clock_timestamp()
		  AND (lease_until IS NULL OR lease_until <= clock_timestamp())
	`)
	if err != nil {
		return 0, err
	}
	return tag.RowsAffected(), nil
}
