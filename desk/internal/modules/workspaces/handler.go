package workspaces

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

func (h *Handler) Create(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	idemKey, ok := utils.ParseIdempotencyKey(r)
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Valid UUID Idempotency-Key header is required.")
		return
	}
	var req CreateRequest
	raw, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit)
	if err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	resp, err := h.svc.Create(r.Context(), p.UserID, idemKey, utils.CanonicalJSONHash(raw), req)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusCreated, "Workspace created.", resp)
}

func (h *Handler) List(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	limit, ok := utils.ParseLimit(r)
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Query parameter limit must be between 1 and 100.")
		return
	}
	cursor := r.URL.Query().Get("cursor")
	resp, err := h.svc.List(r.Context(), p.UserID, limit, cursor)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Workspaces loaded.", resp)
}

func (h *Handler) Get(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	wsID, ok := utils.ParseUUIDParam(r, "workspace_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid workspace_id.")
		return
	}
	resp, err := h.svc.Get(r.Context(), p.UserID, wsID)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Workspace loaded.", resp)
}

func (h *Handler) Update(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	wsID, ok := utils.ParseUUIDParam(r, "workspace_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid workspace_id.")
		return
	}
	var req PatchRequest
	if _, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit); err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	resp, err := h.svc.Update(r.Context(), p.UserID, wsID, req)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Workspace updated.", resp)
}

func (h *Handler) Delete(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	wsID, ok := utils.ParseUUIDParam(r, "workspace_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid workspace_id.")
		return
	}
	if err := h.svc.Delete(r.Context(), p.UserID, wsID); err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Workspace removed.", nil)
}
