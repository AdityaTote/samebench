package service

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"math/rand/v2"
	"time"

	"desk/internal/lib/rabbitmq"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
)

type OutboxPublisher interface {
	Publish(ctx context.Context, msg rabbitmq.Message) error
}

type OutboxRelay struct {
	pool          *pgxpool.Pool
	publisher     OutboxPublisher
	logger        *slog.Logger
	ownerID       string
	pollInterval  time.Duration
	batchSize     int
	leaseDuration time.Duration
	workExchange  string
}

type OutboxParams struct {
	Pool          *pgxpool.Pool
	Publisher     OutboxPublisher
	Logger        *slog.Logger
	PollInterval  time.Duration
	BatchSize     int
	LeaseDuration time.Duration
	WorkExchange  string
}

func NewOutboxRelay(p OutboxParams) *OutboxRelay {
	return &OutboxRelay{
		pool:          p.Pool,
		publisher:     p.Publisher,
		logger:        p.Logger,
		ownerID:       "desk-relay-" + uuid.NewString()[:8],
		pollInterval:  p.PollInterval,
		batchSize:     p.BatchSize,
		leaseDuration: p.LeaseDuration,
		workExchange:  p.WorkExchange,
	}
}

func (r *OutboxRelay) Run(ctx context.Context) {
	ticker := time.NewTicker(r.pollInterval)
	defer ticker.Stop()

	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			if _, err := r.DispatchOnce(ctx); err != nil && !errors.Is(err, context.Canceled) {
				r.logger.Warn("outbox_dispatch_error", "error", err.Error())
			}
		}
	}
}

type outboxRow struct {
	ID            uuid.UUID
	CorrelationID uuid.UUID
	ExchangeName  string
	RoutingKey    string
	Payload       json.RawMessage
	Attempts      int
	Generation    int64
}

// DispatchOnce claims up to batchSize due outbox rows, publishes them with broker confirmation,
// and marks published_at only after confirm. Exported for deterministic integration tests.
func (r *OutboxRelay) DispatchOnce(ctx context.Context) (int, error) {
	tx, err := r.pool.Begin(ctx)
	if err != nil {
		return 0, err
	}
	defer func() { _ = tx.Rollback(context.Background()) }()

	rows, err := tx.Query(ctx, `
		WITH due AS (
			SELECT id
			FROM outbox_events
			WHERE published_at IS NULL
			  AND available_at <= clock_timestamp()
			  AND (lease_until IS NULL OR lease_until <= clock_timestamp())
			ORDER BY available_at, id
			LIMIT $1
			FOR UPDATE SKIP LOCKED
		)
		UPDATE outbox_events AS o
		SET lease_owner = $2,
		    lease_generation = o.lease_generation + 1,
		    lease_until = clock_timestamp() + ($3 * interval '1 second'),
		    dispatch_attempts = o.dispatch_attempts + 1
		FROM due
		WHERE o.id = due.id
		RETURNING o.id, o.correlation_id, o.exchange_name, o.routing_key, o.payload, o.dispatch_attempts, o.lease_generation
	`, r.batchSize, r.ownerID, int(r.leaseDuration.Seconds()))
	if err != nil {
		return 0, err
	}
	var claimed []outboxRow
	for rows.Next() {
		var row outboxRow
		if err := rows.Scan(&row.ID, &row.CorrelationID, &row.ExchangeName, &row.RoutingKey, &row.Payload, &row.Attempts, &row.Generation); err != nil {
			rows.Close()
			return 0, err
		}
		claimed = append(claimed, row)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return 0, err
	}
	if err := tx.Commit(ctx); err != nil {
		return 0, err
	}

	published := 0
	for _, row := range claimed {
		pubCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
		err := r.publisher.Publish(pubCtx, rabbitmq.Message{
			Exchange:      row.ExchangeName,
			RoutingKey:    row.RoutingKey,
			MessageID:     row.ID.String(),
			CorrelationID: row.CorrelationID.String(),
			Body:          row.Payload,
			Mandatory:     row.ExchangeName == r.workExchange || row.RoutingKey == "session.completed.v1",
		})
		cancel()

		if err != nil {
			backoff := computeBackoff(row.Attempts)
			_, _ = r.pool.Exec(context.Background(), `
				UPDATE outbox_events
				SET lease_owner = NULL,
				    lease_until = NULL,
				    available_at = clock_timestamp() + ($4 * interval '1 millisecond')
				WHERE id = $1 AND lease_owner = $2 AND lease_generation = $3 AND published_at IS NULL
			`, row.ID, r.ownerID, row.Generation, backoff.Milliseconds())
			r.logger.Warn("outbox_publish_failed",
				"event_id", row.ID.String(),
				"correlation_id", row.CorrelationID.String(),
				"routing_key", row.RoutingKey,
				"attempts", row.Attempts,
				"error", err.Error(),
			)
			continue
		}

		_, err = r.pool.Exec(context.Background(), `
			UPDATE outbox_events
			SET published_at = clock_timestamp(),
			    lease_owner = NULL,
			    lease_until = NULL
			WHERE id = $1 AND lease_owner = $2 AND lease_generation = $3
		`, row.ID, r.ownerID, row.Generation)
		if err != nil {
			r.logger.Error("outbox_mark_published_failed", "event_id", row.ID.String(), "error", err.Error())
			continue
		}
		published++
	}
	return published, nil
}

func computeBackoff(attempt int) time.Duration {
	if attempt < 1 {
		attempt = 1
	}
	if attempt > 6 {
		attempt = 6
	}
	base := time.Second << (attempt - 1) // 1s, 2s, 4s, 8s, 16s, 32s
	jitter := time.Duration(rand.Int64N(int64(base / 2)))
	return base + jitter
}
