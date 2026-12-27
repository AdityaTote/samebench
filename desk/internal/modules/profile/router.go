package profile

import (
	"net/http"

	"desk/internal/middleware"

	"github.com/go-chi/chi/v5"
)

func RegisterRoutes(r chi.Router, h *Handler, authMW func(http.Handler) http.Handler) {
	r.Group(func(r chi.Router) {
		r.Use(authMW, middleware.NoStore)
		r.Post("/api/v1/profile/avatar/uploads", h.PrepareAvatarUpload)
		r.Patch("/api/v1/onboarding", h.CompleteOnboarding)
		r.Get("/api/v1/profile", h.GetProfile)
		r.Patch("/api/v1/profile", h.UpdateProfile)
		r.Delete("/api/v1/profile", h.ResetProfile)
	})
}
