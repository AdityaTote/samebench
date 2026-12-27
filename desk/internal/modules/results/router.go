package results

import (
	"net/http"

	"desk/internal/middleware"

	"github.com/go-chi/chi/v5"
)

func RegisterRoutes(r chi.Router, h *Handler, authMW func(http.Handler) http.Handler) {
	r.Group(func(r chi.Router) {
		r.Use(authMW, middleware.NoStore)
		r.Get("/api/v1/sessions/{session_id}/post-call", h.GetPostCall)
		r.Get("/api/v1/sessions/{session_id}/transcript", h.GetTranscript)
		r.Get("/api/v1/sessions/{session_id}/artifacts", h.GetSessionArtifact)
		r.Get("/api/v1/workspaces/{workspace_id}/artifacts", h.ListWorkspaceArtifacts)
	})
}
