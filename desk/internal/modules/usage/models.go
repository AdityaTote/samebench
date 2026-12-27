package usage

import (
	"time"

	"github.com/google/uuid"
)

type UsageSummaryResponse struct {
	PlanCode              string     `json:"plan_code"`
	PlanName              string     `json:"plan_name"`
	AccessMode            string     `json:"access_mode"`
	VoiceLimitSeconds     int32      `json:"voice_limit_seconds"`
	VoiceUsedSeconds      int32      `json:"voice_used_seconds"`
	ActiveDurationSeconds int32      `json:"active_duration_seconds"`
	RemainingSeconds      int32      `json:"remaining_seconds"`
	ActiveSessionID       *uuid.UUID `json:"active_session_id"`
	ExpiresAt             *time.Time `json:"expires_at"`
}

type UsageEventItem struct {
	WorkspaceID *uuid.UUID `json:"workspace_id"`
	SessionID   *uuid.UUID `json:"session_id"`
	UsageType   string     `json:"usage_type"`
	Quantity    float64    `json:"quantity"`
	Unit        string     `json:"unit"`
	OccurredAt  time.Time  `json:"occurred_at"`
}
