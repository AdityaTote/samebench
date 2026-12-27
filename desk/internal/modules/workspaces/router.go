package workspaces

import (
	"net/http"

	"desk/internal/middleware"

	"github.com/go-chi/chi/v5"
)

func RegisterRoutes(r chi.Router, h *Handler, authMW func(http.Handler) http.Handler) {
	r.Group(func(r chi.Router) {
		r.Use(authMW, middleware.NoStore)
		r.Post("/api/v1/workspaces", h.Create)
		r.Get("/api/v1/workspaces", h.List)
		r.Get("/api/v1/workspaces/{workspace_id}", h.Get)
		r.Patch("/api/v1/workspaces/{workspace_id}", h.Update)
		r.Delete("/api/v1/workspaces/{workspace_id}", h.Delete)
	})
}
