package results

import (
	"errors"
	"net/http"

	"desk/internal/utils"
)

var (
	ErrNotFound        = errors.New("resource not found")
	ErrSessionNotFinal = errors.New("session not final")
	ErrArchiveUnavail  = errors.New("transcript archive unavailable")
)

func writeError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, ErrNotFound):
		utils.Error(w, http.StatusNotFound, "NOT_FOUND", "Resource not found.")
	case errors.Is(err, ErrSessionNotFinal):
		utils.Error(w, http.StatusConflict, "SESSION_NOT_FINAL", "Transcript is available only after the session ends.")
	case errors.Is(err, ErrArchiveUnavail):
		utils.Error(w, http.StatusServiceUnavailable, "DEPENDENCY_UNAVAILABLE", "Transcript archive is temporarily unavailable.")
	case errors.Is(err, utils.ErrInvalidCursor):
		utils.Error(w, http.StatusBadRequest, "INVALID_CURSOR", "Pagination cursor is invalid.")
	default:
		utils.Error(w, http.StatusInternalServerError, "INTERNAL_ERROR", "An unexpected error occurred.")
	}
}
