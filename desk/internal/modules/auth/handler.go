package auth

import (
	"net/http"
	"time"

	"desk/internal/middleware"
	"desk/internal/utils"

	"github.com/go-chi/chi/v5"
)

type Handler struct {
	svc               *Service
	cookieSecure      bool
	refreshCookieName string
	oauthCookieName   string
	refreshTTL        time.Duration
	oauthTxTTL        time.Duration
	allowedOrigins    []string
}

type HandlerParams struct {
	Service           *Service
	CookieSecure      bool
	RefreshCookieName string
	OAuthCookieName   string
	RefreshTTL        time.Duration
	OAuthTxTTL        time.Duration
	AllowedOrigins    []string
}

func NewHandler(p HandlerParams) *Handler {
	return &Handler{
		svc:               p.Service,
		cookieSecure:      p.CookieSecure,
		refreshCookieName: p.RefreshCookieName,
		oauthCookieName:   p.OAuthCookieName,
		refreshTTL:        p.RefreshTTL,
		oauthTxTTL:        p.OAuthTxTTL,
		allowedOrigins:    p.AllowedOrigins,
	}
}

func (h *Handler) RegisterRoutes(r chi.Router, authMW func(http.Handler) http.Handler) {
	originMW := middleware.RequireOrigin(h.allowedOrigins)

	r.Route("/api/v1/auth", func(r chi.Router) {
		r.Use(middleware.NoStore)
		r.Get("/oauth/google", h.StartGoogleSignin)
		r.With(originMW).Post("/oauth/google/callback", h.FinishGoogleSignin)
		r.With(originMW).Post("/credential/signup", h.Signup)
		r.With(originMW).Post("/credential/signin", h.Signin)
		r.With(originMW).Post("/refresh", h.Refresh)
		r.With(originMW).Post("/logout", h.Logout)
		r.With(authMW, originMW).Post("/oauth/google/link", h.StartGoogleLink)
		r.With(authMW, originMW).Post("/oauth/google/link/callback", h.FinishGoogleLink)
	})
}

func (h *Handler) StartGoogleSignin(w http.ResponseWriter, r *http.Request) {
	res, err := h.svc.StartGoogleSignin(r.Context())
	if err != nil {
		writeError(w, err)
		return
	}
	h.setCookie(w, h.oauthCookieName, res.CookieValue, int(h.oauthTxTTL.Seconds()))
	utils.Success(w, http.StatusOK, "Google sign-in URL created.", res.Response)
}

func (h *Handler) FinishGoogleSignin(w http.ResponseWriter, r *http.Request) {
	var req OAuthCallbackRequest
	if _, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit); err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	cookieVal := h.getCookie(r, h.oauthCookieName)
	h.clearCookie(w, h.oauthCookieName)

	res, err := h.svc.FinishGoogleSignin(r.Context(), cookieVal, req)
	if err != nil {
		writeError(w, err)
		return
	}
	h.setCookie(w, h.refreshCookieName, res.RefreshToken, int(h.refreshTTL.Seconds()))
	if res.Created {
		utils.Success(w, http.StatusCreated, "Account created.", res.Response)
		return
	}
	utils.Success(w, http.StatusOK, "Authentication complete.", res.Response)
}

func (h *Handler) Signup(w http.ResponseWriter, r *http.Request) {
	var req CredentialRequest
	if _, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit); err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	res, err := h.svc.Signup(r.Context(), req)
	if err != nil {
		writeError(w, err)
		return
	}
	h.setCookie(w, h.refreshCookieName, res.RefreshToken, int(h.refreshTTL.Seconds()))
	utils.Success(w, http.StatusCreated, "Account created.", res.Response)
}

func (h *Handler) Signin(w http.ResponseWriter, r *http.Request) {
	var req CredentialRequest
	if _, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit); err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	res, err := h.svc.Signin(r.Context(), req)
	if err != nil {
		writeError(w, err)
		return
	}
	h.setCookie(w, h.refreshCookieName, res.RefreshToken, int(h.refreshTTL.Seconds()))
	utils.Success(w, http.StatusOK, "Authentication complete.", res.Response)
}

func (h *Handler) Refresh(w http.ResponseWriter, r *http.Request) {
	rawRefresh := h.getCookie(r, h.refreshCookieName)
	res, err := h.svc.Refresh(r.Context(), rawRefresh)
	if err != nil {
		writeError(w, err)
		return
	}
	h.setCookie(w, h.refreshCookieName, res.RefreshToken, int(h.refreshTTL.Seconds()))
	utils.Success(w, http.StatusOK, "Login renewed.", res.Response)
}

func (h *Handler) Logout(w http.ResponseWriter, r *http.Request) {
	rawRefresh := h.getCookie(r, h.refreshCookieName)
	if err := h.svc.Logout(r.Context(), rawRefresh); err != nil {
		writeError(w, err)
		return
	}
	h.clearCookie(w, h.refreshCookieName)
	utils.Success(w, http.StatusOK, "Signed out.", nil)
}

func (h *Handler) StartGoogleLink(w http.ResponseWriter, r *http.Request) {
	principal, ok := middleware.PrincipalFromContext(r.Context())
	if !ok {
		utils.Error(w, http.StatusUnauthorized, "UNAUTHORIZED", "Authentication required.")
		return
	}
	var req OAuthLinkStartRequest
	if _, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit); err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	res, err := h.svc.StartGoogleLink(r.Context(), principal.UserID, principal.SessionID, req.Password)
	if err != nil {
		writeError(w, err)
		return
	}
	h.setCookie(w, h.oauthCookieName, res.CookieValue, int(h.oauthTxTTL.Seconds()))
	utils.Success(w, http.StatusOK, "Google linking URL created.", res.Response)
}

func (h *Handler) FinishGoogleLink(w http.ResponseWriter, r *http.Request) {
	principal, ok := middleware.PrincipalFromContext(r.Context())
	if !ok {
		utils.Error(w, http.StatusUnauthorized, "UNAUTHORIZED", "Authentication required.")
		return
	}
	var req OAuthCallbackRequest
	if _, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit); err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	cookieVal := h.getCookie(r, h.oauthCookieName)
	h.clearCookie(w, h.oauthCookieName)

	if err := h.svc.FinishGoogleLink(r.Context(), principal.UserID, principal.SessionID, cookieVal, req); err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Google account linked.", nil)
}

func (h *Handler) setCookie(w http.ResponseWriter, name, value string, maxAge int) {
	http.SetCookie(w, &http.Cookie{
		Name:     name,
		Value:    value,
		Path:     "/",
		MaxAge:   maxAge,
		HttpOnly: true,
		Secure:   h.cookieSecure,
		SameSite: http.SameSiteLaxMode,
	})
}

func (h *Handler) clearCookie(w http.ResponseWriter, name string) {
	http.SetCookie(w, &http.Cookie{
		Name:     name,
		Value:    "",
		Path:     "/",
		MaxAge:   -1,
		HttpOnly: true,
		Secure:   h.cookieSecure,
		SameSite: http.SameSiteLaxMode,
	})
}

func (h *Handler) getCookie(r *http.Request, name string) string {
	c, err := r.Cookie(name)
	if err != nil {
		return ""
	}
	return c.Value
}
