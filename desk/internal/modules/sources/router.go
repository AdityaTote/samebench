package sources

import (
	"net/http"

	"desk/internal/middleware"

	"github.com/go-chi/chi/v5"
)

func RegisterRoutes(r chi.Router, h *Handler, authMW func(http.Handler) http.Handler) {
	r.Group(func(r chi.Router) {
		r.Use(authMW, middleware.NoStore)
		r.Post("/api/v1/workspaces/{workspace_id}/sources/uploads", h.ReserveUpload)
		r.Post("/api/v1/sources/{source_id}/versions/{version}/complete", h.CompleteUpload)
		r.Post("/api/v1/workspaces/{workspace_id}/sources", h.AddSource)
		r.Get("/api/v1/workspaces/{workspace_id}/sources", h.List)
		r.Get("/api/v1/sources/{source_id}", h.Get)
		r.Patch("/api/v1/sources/{source_id}", h.Rename)
		r.Post("/api/v1/sources/{source_id}/versions", h.ReplaceVersion)
		r.Delete("/api/v1/sources/{source_id}", h.Delete)
	})
}
