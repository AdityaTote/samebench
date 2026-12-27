package auth

import (
	"net/http"

	"desk/internal/middleware"

	"github.com/go-chi/chi/v5"
)

func RegisterRoutes(r chi.Router, h *Handler, authMW func(http.Handler) http.Handler) {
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
