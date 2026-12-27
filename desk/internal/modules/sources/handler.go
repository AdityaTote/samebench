package sources

import (
	"net/http"
	"strconv"

	"desk/internal/middleware"
	"desk/internal/utils"

	"github.com/go-chi/chi/v5"
)

type Handler struct {
	svc *Service
}

func NewHandler(svc *Service) *Handler {
	return &Handler{svc: svc}
}

func (h *Handler) ReserveUpload(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	wsID, ok := utils.ParseUUIDParam(r, "workspace_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid workspace_id.")
		return
	}
	idemKey, ok := utils.ParseIdempotencyKey(r)
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Valid UUID Idempotency-Key header is required.")
		return
	}
	var req ReserveUploadRequest
	raw, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit)
	if err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	resp, err := h.svc.ReserveUpload(r.Context(), p.UserID, wsID, idemKey, utils.CanonicalJSONHash(raw), r.URL.Path, req)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusCreated, "Upload prepared.", resp)
}

func (h *Handler) CompleteUpload(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	srcID, ok := utils.ParseUUIDParam(r, "source_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid source_id.")
		return
	}
	verInt, err := strconv.Atoi(chi.URLParam(r, "version"))
	if err != nil || verInt <= 0 {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid version.")
		return
	}
	traceID := middleware.RequestIDFromContext(r.Context()).String()
	resp, alreadyAccepted, err := h.svc.CompleteUpload(r.Context(), p.UserID, srcID, int32(verInt), traceID)
	if err != nil {
		writeError(w, err)
		return
	}
	if alreadyAccepted {
		utils.Success(w, http.StatusOK, "Already accepted.", resp)
		return
	}
	utils.Success(w, http.StatusAccepted, "Source queued.", resp)
}

func (h *Handler) AddSource(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	wsID, ok := utils.ParseUUIDParam(r, "workspace_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid workspace_id.")
		return
	}
	idemKey, ok := utils.ParseIdempotencyKey(r)
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Valid UUID Idempotency-Key header is required.")
		return
	}
	var req AddSourceRequest
	raw, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit)
	if err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	traceID := middleware.RequestIDFromContext(r.Context()).String()
	resp, err := h.svc.AddSource(r.Context(), p.UserID, wsID, idemKey, utils.CanonicalJSONHash(raw), r.URL.Path, traceID, req)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusAccepted, "Source queued.", resp)
}

func (h *Handler) List(w http.ResponseWriter, r *http.Request) {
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
	resp, err := h.svc.List(r.Context(), p.UserID, wsID, limit, r.URL.Query().Get("cursor"))
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Sources loaded.", resp)
}

func (h *Handler) Get(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	srcID, ok := utils.ParseUUIDParam(r, "source_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid source_id.")
		return
	}
	resp, err := h.svc.Get(r.Context(), p.UserID, srcID)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Source loaded.", resp)
}

func (h *Handler) Rename(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	srcID, ok := utils.ParseUUIDParam(r, "source_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid source_id.")
		return
	}
	var req RenameSourceRequest
	if _, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit); err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	resp, err := h.svc.Rename(r.Context(), p.UserID, srcID, req.Title)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Source updated.", resp)
}

func (h *Handler) ReplaceVersion(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	srcID, ok := utils.ParseUUIDParam(r, "source_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid source_id.")
		return
	}
	idemKey, ok := utils.ParseIdempotencyKey(r)
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Valid UUID Idempotency-Key header is required.")
		return
	}
	var req ReplaceVersionRequest
	raw, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit)
	if err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	traceID := middleware.RequestIDFromContext(r.Context()).String()
	up, queued, err := h.svc.ReplaceVersion(r.Context(), p.UserID, srcID, idemKey, utils.CanonicalJSONHash(raw), r.URL.Path, traceID, req)
	if err != nil {
		writeError(w, err)
		return
	}
	if up != nil {
		utils.Success(w, http.StatusCreated, "Upload prepared.", up)
		return
	}
	utils.Success(w, http.StatusAccepted, "Source queued.", queued)
}

func (h *Handler) Delete(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	srcID, ok := utils.ParseUUIDParam(r, "source_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid source_id.")
		return
	}
	if err := h.svc.Delete(r.Context(), p.UserID, srcID); err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Source removed.", nil)
}
