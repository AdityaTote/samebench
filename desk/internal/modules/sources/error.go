package sources

import (
	"errors"
	"net/http"

	"desk/internal/lib/s3"
	"desk/internal/service"
	"desk/internal/utils"
)

var (
	ErrNotFound          = errors.New("source or workspace not found")
	ErrTooLarge          = errors.New("source too large")
	ErrUnsupportedType   = errors.New("unsupported file type")
	ErrUploadNotFound    = errors.New("upload not found")
	ErrUploadMismatch    = errors.New("upload metadata mismatch")
	ErrVersionSuperseded = errors.New("version superseded")
	ErrInvalidURL        = errors.New("invalid url")
	ErrInvalidText       = errors.New("invalid text")
	ErrStorageUnavail    = errors.New("storage unavailable")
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
		utils.Error(w, http.StatusNotFound, "NOT_FOUND", "Resource not found.")
	case errors.Is(err, ErrTooLarge):
		utils.Error(w, http.StatusRequestEntityTooLarge, "TOO_LARGE", "Input exceeds the allowed size limit.")
	case errors.Is(err, ErrUnsupportedType):
		utils.Error(w, http.StatusUnsupportedMediaType, "UNSUPPORTED_TYPE", "File type is not supported.")
	case errors.Is(err, ErrUploadNotFound), errors.Is(err, s3.ErrObjectNotFound):
		utils.Error(w, http.StatusConflict, "UPLOAD_NOT_FOUND", "Uploaded object was not found in storage.")
	case errors.Is(err, ErrVersionSuperseded):
		utils.Error(w, http.StatusConflict, "VERSION_SUPERSEDED", "This source version is no longer pending.")
	case errors.Is(err, ErrUploadMismatch):
		utils.Error(w, http.StatusUnprocessableEntity, "UPLOAD_MISMATCH", "Uploaded file metadata does not match the reservation.")
	case errors.Is(err, ErrInvalidURL):
		utils.Error(w, http.StatusUnprocessableEntity, "INVALID_URL", "Provide a valid public http or https URL.")
	case errors.Is(err, ErrInvalidText):
		utils.Error(w, http.StatusUnprocessableEntity, "INVALID_TEXT", "Provide non-blank text.")
	case errors.Is(err, service.ErrIdempotencyConflict):
		utils.Error(w, http.StatusConflict, "IDEMPOTENCY_CONFLICT", "Idempotency-Key was reused with a different payload.")
	case errors.Is(err, utils.ErrInvalidCursor):
		utils.Error(w, http.StatusBadRequest, "INVALID_CURSOR", "Pagination cursor is invalid.")
	case errors.Is(err, ErrStorageUnavail):
		utils.Error(w, http.StatusServiceUnavailable, "DEPENDENCY_UNAVAILABLE", "Storage service is temporarily unavailable.")
	default:
		utils.Error(w, http.StatusInternalServerError, "INTERNAL_ERROR", "An unexpected error occurred.")
	}
}
