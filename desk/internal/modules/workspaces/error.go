package workspaces

import (
	"errors"
	"net/http"

	"desk/internal/service"
	"desk/internal/utils"
)

var (
	ErrNotFound       = errors.New("workspace not found")
	ErrCallInProgress = errors.New("call in progress")
)

type ValidationError struct {
	Fields []utils.FieldError
}

func (e *ValidationError) Error() string { return "validation failed" }

func writeError(w http.ResponseWriter, err error) {
	var ve *ValidationError
	switch {
	case errors.As(err, &ve):
		utils.ErrorWithFields(w, http.StatusUnprocessableEntity, "VALIDATION_FAILED", "Check the submitted fields.", ve.Fields)
	case errors.Is(err, ErrNotFound):
		utils.Error(w, http.StatusNotFound, "NOT_FOUND", "Workspace not found.")
	case errors.Is(err, ErrCallInProgress):
		utils.Error(w, http.StatusConflict, "CALL_IN_PROGRESS", "Cannot remove workspace while a call is in progress.")
	case errors.Is(err, service.ErrIdempotencyConflict):
		utils.Error(w, http.StatusConflict, "IDEMPOTENCY_CONFLICT", "Idempotency-Key was reused with a different payload.")
	case errors.Is(err, utils.ErrInvalidCursor):
		utils.Error(w, http.StatusBadRequest, "INVALID_CURSOR", "Pagination cursor is invalid.")
	default:
		utils.Error(w, http.StatusInternalServerError, "INTERNAL_ERROR", "An unexpected error occurred.")
	}
}
