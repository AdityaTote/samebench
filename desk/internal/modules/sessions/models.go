package sessions

import (
	"time"

	"github.com/google/uuid"
)

type JoinRequest struct {
	InitialInstruction *string `json:"initial_instruction"`
}

type VoiceGrant struct {
	SignalingURL string `json:"signaling_url"`
	JoinToken    string `json:"join_token"`
	ExpiresIn    int    `json:"expires_in"`
}

type JoinResponse struct {
	SessionID     uuid.UUID  `json:"session_id"`
	WorkspaceID   uuid.UUID  `json:"workspace_id"`
	Status        string     `json:"status"`
	BudgetSeconds int32      `json:"budget_seconds"`
	Voice         VoiceGrant `json:"voice"`
}

type SessionResponse struct {
	SessionID       uuid.UUID  `json:"session_id"`
	WorkspaceID     uuid.UUID  `json:"workspace_id"`
	Title           *string    `json:"title"`
	Status          string     `json:"status"`
	CreatedAt       time.Time  `json:"created_at"`
	StartedAt       *time.Time `json:"started_at"`
	EndedAt         *time.Time `json:"ended_at"`
	ReconnectUntil  *time.Time `json:"reconnect_until"`
	DurationSeconds int32      `json:"duration_seconds"`
	BudgetSeconds   *int32     `json:"budget_seconds"`
	EndReason       *string    `json:"end_reason"`
}

type sessionIdempotencyRef struct {
	SessionID uuid.UUID `json:"session_id"`
}
