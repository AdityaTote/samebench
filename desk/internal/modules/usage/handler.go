package usage

import (
	"net/http"
	"strings"

	"desk/internal/middleware"
	"desk/internal/utils"

	"github.com/google/uuid"
)

type Handler struct {
	svc *Service
}

func NewHandler(svc *Service) *Handler {
	return &Handler{svc: svc}
}

func (h *Handler) GetSummary(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	resp, err := h.svc.GetSummary(r.Context(), p.UserID)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Usage loaded.", resp)
}

func (h *Handler) ListEvents(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	limit, ok := utils.ParseLimit(r)
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Query parameter limit must be between 1 and 100.")
		return
	}
	var wsID, sessID *uuid.UUID
	if raw := strings.TrimSpace(r.URL.Query().Get("workspace_id")); raw != "" {
		parsed, err := uuid.Parse(raw)
		if err != nil {
			utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid workspace_id.")
			return
		}
		wsID = &parsed
	}
	if raw := strings.TrimSpace(r.URL.Query().Get("session_id")); raw != "" {
		parsed, err := uuid.Parse(raw)
		if err != nil {
			utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid session_id.")
			return
		}
		sessID = &parsed
	}
	resp, err := h.svc.ListEvents(r.Context(), p.UserID, wsID, sessID, limit, r.URL.Query().Get("cursor"))
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Usage history loaded.", resp)
}
