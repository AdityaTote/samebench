package health

import "github.com/go-chi/chi/v5"

func RegisterRoutes(r chi.Router, h *Handler) {
	r.Get("/api/health", h.Health)
	r.Get("/api/ready", h.Ready)
}
