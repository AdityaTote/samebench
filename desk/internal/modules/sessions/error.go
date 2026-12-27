package sessions

import (
	"errors"
	"net/http"

	"desk/internal/service"
	"desk/internal/utils"
)

var (
	ErrNotFound          = errors.New("resource not found")
	ErrAccountRestricted = errors.New("account restricted")
	ErrNoEntitlement     = errors.New("no entitlement")
	ErrPlanExpired       = errors.New("plan expired")
	ErrVoiceLimitReached = errors.New("voice limit reached")
	ErrNoReadySource     = errors.New("no ready source")
	ErrCallInProgress    = errors.New("call in progress")
	ErrReconnectExpired  = errors.New("reconnect expired")
	ErrNotJoinable       = errors.New("session not joinable")
	ErrSigningFailed     = errors.New("voice token signing failed")
)

type SessionAlreadyStartedError struct {
	SessionID string
}

func (e *SessionAlreadyStartedError) Error() string { return "session already started" }

type ValidationError struct {
	Fields []utils.FieldError
}

func (e *ValidationError) Error() string { return "validation failed" }

func writeError(w http.ResponseWriter, err error) {
	var ve *ValidationError
	var ase *SessionAlreadyStartedError
	switch {
	case errors.As(err, &ve):
		utils.ErrorWithFields(w, http.StatusUnprocessableEntity, "VALIDATION_FAILED", "Check the submitted fields.", ve.Fields)
	case errors.As(err, &ase):
		utils.ErrorWithSessionID(w, http.StatusConflict, "SESSION_ALREADY_STARTED", "This call has already started.", ase.SessionID)
	case errors.Is(err, ErrNotFound):
		utils.Error(w, http.StatusNotFound, "NOT_FOUND", "Resource not found.")
	case errors.Is(err, ErrAccountRestricted):
		utils.Error(w, http.StatusForbidden, "ACCOUNT_RESTRICTED", "Account access is restricted.")
	case errors.Is(err, ErrNoEntitlement):
		utils.Error(w, http.StatusForbidden, "NO_ENTITLEMENT", "No active plan assignment found.")
	case errors.Is(err, ErrPlanExpired):
		utils.Error(w, http.StatusForbidden, "PLAN_EXPIRED", "Your plan has expired.")
	case errors.Is(err, ErrVoiceLimitReached):
		utils.Error(w, http.StatusForbidden, "VOICE_LIMIT_REACHED", "Your voice allowance has been reached.")
	case errors.Is(err, ErrNoReadySource):
		utils.Error(w, http.StatusConflict, "NO_READY_SOURCE", "Wait for a searchable source.")
	case errors.Is(err, ErrCallInProgress):
		utils.Error(w, http.StatusConflict, "CALL_IN_PROGRESS", "Another call is already in progress.")
	case errors.Is(err, ErrReconnectExpired):
		utils.Error(w, http.StatusConflict, "RECONNECT_EXPIRED", "The reconnect window has expired.")
	case errors.Is(err, ErrNotJoinable):
		utils.Error(w, http.StatusConflict, "SESSION_NOT_JOINABLE", "This session cannot be joined.")
	case errors.Is(err, service.ErrIdempotencyConflict):
		utils.Error(w, http.StatusConflict, "IDEMPOTENCY_CONFLICT", "Idempotency-Key was reused with a different payload.")
	case errors.Is(err, utils.ErrInvalidCursor):
		utils.Error(w, http.StatusBadRequest, "INVALID_CURSOR", "Pagination cursor is invalid.")
	default:
		utils.Error(w, http.StatusInternalServerError, "INTERNAL_ERROR", "An unexpected error occurred.")
	}
}
