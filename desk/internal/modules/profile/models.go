package profile

import (
	"time"

	"desk/internal/lib/s3"
	"desk/internal/utils"

	"github.com/google/uuid"
)

type AvatarUploadRequest struct {
	Filename       string `json:"filename"`
	MimeType       string `json:"mime_type"`
	SizeBytes      int64  `json:"size_bytes"`
	ChecksumSHA256 string `json:"checksum_sha256"`
}

type AvatarUploadResponse struct {
	Upload            *s3.PresignedUpload `json:"upload"`
	AvatarUploadToken string              `json:"avatar_upload_token"`
}

type avatarIdempotencyRef struct {
	ObjectKey      string `json:"object_key"`
	MimeType       string `json:"mime_type"`
	SizeBytes      int64  `json:"size_bytes"`
	ChecksumSHA256 string `json:"checksum_sha256"`
}

type OnboardingRequest struct {
	DisplayName       utils.OptionalStringPatch `json:"display_name"`
	PreferredLanguage utils.OptionalStringPatch `json:"preferred_language"`
	Preferences       utils.OptionalRawPatch    `json:"preferences"`
	AvatarUploadToken utils.OptionalStringPatch `json:"avatar_upload_token"`
}

type ProfilePatchRequest struct {
	DisplayName       utils.OptionalStringPatch `json:"display_name"`
	PreferredLanguage utils.OptionalStringPatch `json:"preferred_language"`
	Preferences       utils.OptionalRawPatch    `json:"preferences"`
	AvatarUploadToken utils.OptionalStringPatch `json:"avatar_upload_token"`
}

type ProfileResponse struct {
	UserID            uuid.UUID      `json:"user_id"`
	Email             string         `json:"email"`
	DisplayName       *string        `json:"display_name"`
	PreferredLanguage *string        `json:"preferred_language"`
	Preferences       map[string]any `json:"preferences"`
	AvatarURL         *string        `json:"avatar_url"`
	Onboarding        bool           `json:"onboarding"`
	UpdatedAt         time.Time      `json:"updated_at"`
}
