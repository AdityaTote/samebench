package sessions

import (
	"net/http"

	"desk/internal/middleware"

	"github.com/go-chi/chi/v5"
)

func RegisterRoutes(r chi.Router, h *Handler, authMW func(http.Handler) http.Handler) {
	r.Group(func(r chi.Router) {
		r.Use(authMW, middleware.NoStore)
		r.Post("/api/v1/workspaces/{workspace_id}/sessions", h.Join)
		r.Post("/api/v1/sessions/{session_id}/join-token", h.RenewJoinToken)
		r.Get("/api/v1/workspaces/{workspace_id}/sessions", h.List)
		r.Get("/api/v1/sessions/{session_id}", h.Get)
	})
}
