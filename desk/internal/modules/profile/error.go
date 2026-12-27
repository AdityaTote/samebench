package profile

import (
	"errors"
	"net/http"

	"desk/internal/lib/s3"
	"desk/internal/lib/tokens"
	"desk/internal/service"
	"desk/internal/utils"
)

var (
	ErrNotFound          = errors.New("profile not found")
	ErrTooLarge          = errors.New("avatar too large")
	ErrUnsupportedType   = errors.New("unsupported avatar type")
	ErrUploadNotFound    = errors.New("avatar upload not found")
	ErrInvalidAvatar     = errors.New("invalid avatar")
	ErrDependencyUnavail = errors.New("storage unavailable")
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
		utils.Error(w, http.StatusNotFound, "NOT_FOUND", "Profile not found.")
	case errors.Is(err, ErrTooLarge):
		utils.Error(w, http.StatusRequestEntityTooLarge, "TOO_LARGE", "Avatar exceeds the maximum allowed size.")
	case errors.Is(err, ErrUnsupportedType):
		utils.Error(w, http.StatusUnsupportedMediaType, "UNSUPPORTED_TYPE", "Avatar must be PNG, JPEG, or WebP.")
	case errors.Is(err, ErrUploadNotFound), errors.Is(err, s3.ErrObjectNotFound):
		utils.Error(w, http.StatusConflict, "UPLOAD_NOT_FOUND", "Avatar upload not found in storage.")
	case errors.Is(err, ErrInvalidAvatar), errors.Is(err, tokens.ErrInvalidToken), errors.Is(err, tokens.ErrExpiredReceipt):
		utils.Error(w, http.StatusUnprocessableEntity, "INVALID_AVATAR", "Avatar receipt or image metadata is invalid.")
	case errors.Is(err, service.ErrIdempotencyConflict):
		utils.Error(w, http.StatusConflict, "IDEMPOTENCY_CONFLICT", "Idempotency-Key was reused with a different payload.")
	case errors.Is(err, ErrDependencyUnavail):
		utils.Error(w, http.StatusServiceUnavailable, "DEPENDENCY_UNAVAILABLE", "Storage service is temporarily unavailable.")
	default:
		utils.Error(w, http.StatusInternalServerError, "INTERNAL_ERROR", "An unexpected error occurred.")
	}
}
