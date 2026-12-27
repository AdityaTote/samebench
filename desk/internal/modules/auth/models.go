package auth

import "github.com/google/uuid"

type CredentialRequest struct {
	Email    string `json:"email"`
	Password string `json:"password"`
}

type OAuthCallbackRequest struct {
	Code  string `json:"code"`
	State string `json:"state"`
}

type OAuthLinkStartRequest struct {
	Password string `json:"password"`
}

type OAuthStartResponse struct {
	URL       string `json:"url"`
	ExpiresIn int    `json:"expires_in"`
}

type AuthResponse struct {
	UserID      uuid.UUID `json:"user_id"`
	Onboarding  bool      `json:"onboarding"`
	AccessToken string    `json:"access_token"`
	TokenType   string    `json:"token_type"`
	ExpiresIn   int       `json:"expires_in"`
}

type AuthResult struct {
	Response     AuthResponse
	RefreshToken string
	Created      bool
}

type OAuthStartResult struct {
	Response    OAuthStartResponse
	CookieValue string
}
