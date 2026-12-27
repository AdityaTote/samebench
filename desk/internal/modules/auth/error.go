package auth

import (
	"errors"
	"net/http"

	"desk/internal/lib/oauth"
	"desk/internal/utils"
)

var (
	ErrAccountExists      = errors.New("account already exists")
	ErrInvalidCredentials = errors.New("invalid credentials")
	ErrInvalidRefresh     = errors.New("invalid refresh token")
	ErrInvalidOAuthState  = errors.New("invalid oauth state")
	ErrInvalidGoogleProof = errors.New("invalid google proof")
	ErrLinkRequired       = errors.New("account linking required")
	ErrAlreadyLinked      = errors.New("google account already linked")
	ErrLinkMismatch       = errors.New("google link mismatch")
	ErrIdentityInUse      = errors.New("google identity already linked to another account")
	ErrAccountRestricted  = errors.New("account restricted")
	ErrValidationFailed   = errors.New("validation failed")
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
	case errors.Is(err, ErrValidationFailed):
		utils.Error(w, http.StatusUnprocessableEntity, "VALIDATION_FAILED", "Check the submitted fields.")
	case errors.Is(err, ErrAccountExists):
		utils.Error(w, http.StatusConflict, "ACCOUNT_EXISTS", "An account with this email already exists.")
	case errors.Is(err, ErrInvalidCredentials):
		utils.Error(w, http.StatusUnauthorized, "INVALID_CREDENTIALS", "Authentication failed.")
	case errors.Is(err, ErrAccountRestricted):
		utils.Error(w, http.StatusForbidden, "ACCOUNT_RESTRICTED", "Account access is restricted.")
	case errors.Is(err, ErrInvalidRefresh):
		utils.Error(w, http.StatusUnauthorized, "INVALID_REFRESH", "Refresh token is invalid or expired.")
	case errors.Is(err, ErrInvalidOAuthState):
		utils.Error(w, http.StatusBadRequest, "INVALID_OAUTH_STATE", "OAuth transaction is invalid or expired.")
	case errors.Is(err, ErrInvalidGoogleProof), errors.Is(err, oauth.ErrInvalidProof):
		utils.Error(w, http.StatusUnauthorized, "INVALID_GOOGLE_PROOF", "Google identity could not be verified.")
	case errors.Is(err, ErrLinkRequired):
		utils.Error(w, http.StatusConflict, "LINK_REQUIRED", "An account with this email exists. Sign in with password and link Google.")
	case errors.Is(err, ErrAlreadyLinked):
		utils.Error(w, http.StatusConflict, "ALREADY_LINKED", "A Google account is already linked.")
	case errors.Is(err, ErrLinkMismatch):
		utils.Error(w, http.StatusForbidden, "LINK_MISMATCH", "Google account does not match the signed-in account.")
	case errors.Is(err, ErrIdentityInUse):
		utils.Error(w, http.StatusConflict, "IDENTITY_IN_USE", "This Google account is already linked elsewhere.")
	case errors.Is(err, oauth.ErrDisabled):
		utils.Error(w, http.StatusServiceUnavailable, "DEPENDENCY_UNAVAILABLE", "Google authentication is not available.")
	default:
		utils.Error(w, http.StatusInternalServerError, "INTERNAL_ERROR", "An unexpected error occurred.")
	}
}
