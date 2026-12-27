package usage

import (
	"errors"
	"net/http"

	"desk/internal/utils"
)

var (
	ErrNoEntitlement = errors.New("no entitlement")
	ErrNotFound      = errors.New("resource not found")
)

func writeError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, ErrNoEntitlement):
		utils.Error(w, http.StatusForbidden, "NO_ENTITLEMENT", "No active plan assignment found.")
	case errors.Is(err, ErrNotFound):
		utils.Error(w, http.StatusNotFound, "NOT_FOUND", "Resource not found.")
	case errors.Is(err, utils.ErrInvalidCursor):
		utils.Error(w, http.StatusBadRequest, "INVALID_CURSOR", "Pagination cursor is invalid.")
	default:
		utils.Error(w, http.StatusInternalServerError, "INTERNAL_ERROR", "An unexpected error occurred.")
	}
}
