package service

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

var (
	ErrIdempotencyConflict = errors.New("idempotency key reused with different payload")
	ErrIdempotencyNotFound = errors.New("idempotency record not found")
)

const IdempotencyWindow = 24 * time.Hour

type IdempotencyRecord struct {
	ID           uuid.UUID
	RequestHash  string
	ResourceRefs json.RawMessage
}

// GetIdempotency looks up an unexpired idempotency record inside tx (or pool via Querier).
func GetIdempotency(ctx context.Context, tx pgx.Tx, userID uuid.UUID, method, path string, key uuid.UUID, requestHash string) (*IdempotencyRecord, error) {
	var rec IdempotencyRecord
	err := tx.QueryRow(ctx, `
		SELECT id, request_hash, resource_refs
		FROM idempotency_keys
		WHERE user_id = $1 AND method = $2 AND path = $3 AND idempotency_key = $4
		  AND expires_at > now()
	`, userID, method, path, key).Scan(&rec.ID, &rec.RequestHash, &rec.ResourceRefs)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrIdempotencyNotFound
		}
		return nil, fmt.Errorf("lookup idempotency key: %w", err)
	}
	if rec.RequestHash != requestHash {
		return nil, ErrIdempotencyConflict
	}
	return &rec, nil
}

// SaveIdempotency persists a scoped idempotency record within tx. Never store signed URLs or tokens in refs.
func SaveIdempotency(ctx context.Context, tx pgx.Tx, userID uuid.UUID, method, path string, key uuid.UUID, requestHash string, refs any) error {
	raw, err := json.Marshal(refs)
	if err != nil {
		return fmt.Errorf("marshal idempotency refs: %w", err)
	}
	_, err = tx.Exec(ctx, `
		INSERT INTO idempotency_keys (user_id, idempotency_key, method, path, request_hash, resource_refs, expires_at)
		VALUES ($1, $2, $3, $4, $5, $6, now() + interval '24 hours')
	`, userID, key, method, path, requestHash, raw)
	if err != nil {
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == "23505" {
			return ErrIdempotencyConflict
		}
		return fmt.Errorf("insert idempotency key: %w", err)
	}
	return nil
}

// LockIdempotencyKey acquires a transaction-scoped advisory lock for (user, method, path, key)
// so concurrent retries serialize cleanly before checking or inserting.
func LockIdempotencyKey(ctx context.Context, tx pgx.Tx, userID uuid.UUID, method, path string, key uuid.UUID) error {
	lockKey := fmt.Sprintf("idem:%s:%s:%s:%s", userID, method, path, key)
	_, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtextextended($1, 0))`, lockKey)
	if err != nil {
		return fmt.Errorf("advisory lock idempotency key: %w", err)
	}
	return nil
}
