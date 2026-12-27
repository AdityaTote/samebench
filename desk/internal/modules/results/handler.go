package results

import (
	"net/http"

	"desk/internal/middleware"
	"desk/internal/utils"
)

type Handler struct {
	svc *Service
}

func NewHandler(svc *Service) *Handler {
	return &Handler{svc: svc}
}

func (h *Handler) GetPostCall(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	sessionID, ok := utils.ParseUUIDParam(r, "session_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid session_id.")
		return
	}
	resp, err := h.svc.GetPostCall(r.Context(), p.UserID, sessionID)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Post-call status loaded.", resp)
}

func (h *Handler) GetTranscript(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	sessionID, ok := utils.ParseUUIDParam(r, "session_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid session_id.")
		return
	}
	limit, ok := utils.ParseLimit(r)
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Query parameter limit must be between 1 and 100.")
		return
	}
	resp, err := h.svc.GetTranscript(r.Context(), p.UserID, sessionID, limit, r.URL.Query().Get("cursor"))
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Transcript loaded.", resp)
}

func (h *Handler) GetSessionArtifact(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	sessionID, ok := utils.ParseUUIDParam(r, "session_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid session_id.")
		return
	}
	resp, err := h.svc.GetSessionArtifact(r.Context(), p.UserID, sessionID)
	if err != nil {
		writeError(w, err)
		return
	}
	msg := "Report loaded."
	if resp.Status != "completed" {
		msg = "Report pending."
	}
	utils.Success(w, http.StatusOK, msg, resp)
}

func (h *Handler) ListWorkspaceArtifacts(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	wsID, ok := utils.ParseUUIDParam(r, "workspace_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid workspace_id.")
		return
	}
	limit, ok := utils.ParseLimit(r)
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Query parameter limit must be between 1 and 100.")
		return
	}
	resp, err := h.svc.ListWorkspaceArtifacts(r.Context(), p.UserID, wsID, limit, r.URL.Query().Get("cursor"))
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Reports loaded.", resp)
}
