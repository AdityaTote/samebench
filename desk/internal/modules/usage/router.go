package usage

import (
	"net/http"

	"desk/internal/middleware"

	"github.com/go-chi/chi/v5"
)

func RegisterRoutes(r chi.Router, h *Handler, authMW func(http.Handler) http.Handler) {
	r.Group(func(r chi.Router) {
		r.Use(authMW, middleware.NoStore)
		r.Get("/api/v1/profile/usage", h.GetSummary)
		r.Get("/api/v1/profile/usage/events", h.ListEvents)
	})
}
