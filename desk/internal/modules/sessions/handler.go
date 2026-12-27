package sessions

import (
	"bytes"
	"io"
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

func (h *Handler) Join(w http.ResponseWriter, r *http.Request) {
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

	var req JoinRequest
	var raw []byte
	if r.Body != nil {
		peek, _ := io.ReadAll(io.LimitReader(r.Body, utils.DefaultJSONBodyLimit+1))
		if len(bytes.TrimSpace(peek)) > 0 {
			r.Body = io.NopCloser(bytes.NewReader(peek))
			decodedRaw, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit)
			if err != nil {
				utils.WriteDecodeError(w, err)
				return
			}
			raw = decodedRaw
		} else {
			raw = []byte("{}")
		}
	} else {
		raw = []byte("{}")
	}

	resp, replayed, err := h.svc.Join(r.Context(), p.UserID, wsID, idemKey, utils.CanonicalJSONHash(raw), r.URL.Path, req)
	if err != nil {
		writeError(w, err)
		return
	}
	if replayed {
		utils.Success(w, http.StatusOK, "Call ready to connect.", resp)
		return
	}
	utils.Success(w, http.StatusCreated, "Call ready to connect.", resp)
}

func (h *Handler) RenewJoinToken(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	sessionID, ok := utils.ParseUUIDParam(r, "session_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid session_id.")
		return
	}
	resp, err := h.svc.RenewJoinToken(r.Context(), p.UserID, sessionID)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Voice token renewed.", resp)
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
	utils.Success(w, http.StatusOK, "Sessions loaded.", resp)
}

func (h *Handler) Get(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	sessionID, ok := utils.ParseUUIDParam(r, "session_id")
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Invalid session_id.")
		return
	}
	resp, err := h.svc.Get(r.Context(), p.UserID, sessionID)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Session loaded.", resp)
}
