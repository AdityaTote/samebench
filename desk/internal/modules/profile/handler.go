package profile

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

func (h *Handler) PrepareAvatarUpload(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	idemKey, ok := utils.ParseIdempotencyKey(r)
	if !ok {
		utils.Error(w, http.StatusBadRequest, "BAD_REQUEST", "Valid UUID Idempotency-Key header is required.")
		return
	}
	var req AvatarUploadRequest
	raw, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit)
	if err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	resp, err := h.svc.PrepareAvatarUpload(r.Context(), p.UserID, idemKey, utils.CanonicalJSONHash(raw), req)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusCreated, "Avatar upload prepared.", resp)
}

func (h *Handler) CompleteOnboarding(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	var req OnboardingRequest
	if _, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit); err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	resp, err := h.svc.CompleteOnboarding(r.Context(), p.UserID, req)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Onboarding complete.", resp)
}

func (h *Handler) GetProfile(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	resp, err := h.svc.GetProfile(r.Context(), p.UserID)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Profile loaded.", resp)
}

func (h *Handler) UpdateProfile(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	var req ProfilePatchRequest
	if _, err := utils.DecodeStrictJSON(w, r, &req, utils.DefaultJSONBodyLimit); err != nil {
		utils.WriteDecodeError(w, err)
		return
	}
	resp, err := h.svc.UpdateProfile(r.Context(), p.UserID, req)
	if err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Profile updated.", resp)
}

func (h *Handler) ResetProfile(w http.ResponseWriter, r *http.Request) {
	p, _ := middleware.PrincipalFromContext(r.Context())
	if err := h.svc.ResetProfile(r.Context(), p.UserID); err != nil {
		writeError(w, err)
		return
	}
	utils.Success(w, http.StatusOK, "Profile reset.", nil)
}
