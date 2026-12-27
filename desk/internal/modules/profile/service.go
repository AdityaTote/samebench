package profile

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"image"
	_ "image/jpeg"
	_ "image/png"
	"strings"
	"time"
	"unicode/utf8"

	"desk/internal/lib/s3"
	"desk/internal/lib/tokens"
	"desk/internal/modules/profile/repository"
	"desk/internal/service"
	"desk/internal/utils"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	_ "golang.org/x/image/webp"
)

type Service struct {
	pool             *pgxpool.Pool
	q                *repository.Queries
	storage          *s3.Client
	tokens           *tokens.Manager
	avatarMaxBytes   int64
	uploadURLTTL     time.Duration
	avatarReadURLTTL time.Duration
}

type ServiceParams struct {
	Pool             *pgxpool.Pool
	Storage          *s3.Client
	Tokens           *tokens.Manager
	AvatarMaxBytes   int64
	UploadURLTTL     time.Duration
	AvatarReadURLTTL time.Duration
}

func NewService(p ServiceParams) *Service {
	return &Service{
		pool:             p.Pool,
		q:                repository.New(p.Pool),
		storage:          p.Storage,
		tokens:           p.Tokens,
		avatarMaxBytes:   p.AvatarMaxBytes,
		uploadURLTTL:     p.UploadURLTTL,
		avatarReadURLTTL: p.AvatarReadURLTTL,
	}
}

func (s *Service) PrepareAvatarUpload(ctx context.Context, userID, idempotencyKey uuid.UUID, reqHash string, req AvatarUploadRequest) (*AvatarUploadResponse, error) {
	mimeType := strings.ToLower(strings.TrimSpace(req.MimeType))
	ext, ok := utils.ClassifyAvatarMIME(mimeType)
	if !ok {
		return nil, ErrUnsupportedType
	}
	if req.SizeBytes <= 0 {
		return nil, &ValidationError{Fields: []utils.FieldError{{Field: "size_bytes", Reason: "Must be greater than zero."}}}
	}
	if req.SizeBytes > s.avatarMaxBytes {
		return nil, ErrTooLarge
	}
	if !utils.IsValidSHA256Base64(req.ChecksumSHA256) {
		return nil, &ValidationError{Fields: []utils.FieldError{{Field: "checksum_sha256", Reason: "Must be valid Base64 SHA-256 digest."}}}
	}
	if strings.TrimSpace(req.Filename) == "" {
		return nil, &ValidationError{Fields: []utils.FieldError{{Field: "filename", Reason: "Enter a filename."}}}
	}

	const method = "POST"
	const path = "/api/v1/profile/avatar/uploads"

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, fmt.Errorf("begin avatar upload tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()

	if err := service.LockIdempotencyKey(ctx, tx, userID, method, path, idempotencyKey); err != nil {
		return nil, err
	}

	var ref avatarIdempotencyRef
	existing, err := service.GetIdempotency(ctx, tx, userID, method, path, idempotencyKey, reqHash)
	if err == nil {
		if err := json.Unmarshal(existing.ResourceRefs, &ref); err != nil {
			return nil, fmt.Errorf("decode avatar idempotency ref: %w", err)
		}
	} else if errors.Is(err, service.ErrIdempotencyNotFound) {
		ref = avatarIdempotencyRef{
			ObjectKey:      fmt.Sprintf("avatars/%s/%s%s", userID.String(), uuid.NewString(), ext),
			MimeType:       mimeType,
			SizeBytes:      req.SizeBytes,
			ChecksumSHA256: strings.TrimSpace(req.ChecksumSHA256),
		}
		if err := service.SaveIdempotency(ctx, tx, userID, method, path, idempotencyKey, reqHash, ref); err != nil {
			return nil, err
		}
	} else {
		return nil, err
	}

	if err := tx.Commit(ctx); err != nil {
		return nil, fmt.Errorf("commit avatar upload tx: %w", err)
	}

	presigned, err := s.storage.PresignPutObject(ctx, ref.ObjectKey, ref.MimeType, ref.ChecksumSHA256, s.uploadURLTTL)
	if err != nil {
		return nil, ErrDependencyUnavail
	}
	receipt, err := s.tokens.SignAvatarReceipt(tokens.AvatarReceipt{
		UserID:         userID,
		ObjectKey:      ref.ObjectKey,
		MimeType:       ref.MimeType,
		SizeBytes:      ref.SizeBytes,
		ChecksumSHA256: ref.ChecksumSHA256,
		ExpiresAt:      presigned.ExpiresAt,
	})
	if err != nil {
		return nil, err
	}

	return &AvatarUploadResponse{
		Upload:            presigned,
		AvatarUploadToken: receipt,
	}, nil
}

func (s *Service) GetProfile(ctx context.Context, userID uuid.UUID) (*ProfileResponse, error) {
	row, err := s.q.GetProfile(ctx, userID)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, fmt.Errorf("get profile: %w", err)
	}
	return s.toResponse(ctx, row.UserID, row.Email, row.DisplayName, row.AvatarKey, row.PreferredLanguage, row.Preferences, row.OnboardingCompleted, row.UpdatedAt)
}

func (s *Service) CompleteOnboarding(ctx context.Context, userID uuid.UUID, req OnboardingRequest) (*ProfileResponse, error) {
	if !req.DisplayName.Set || req.DisplayName.Value == nil {
		return nil, &ValidationError{Fields: []utils.FieldError{{Field: "display_name", Reason: "Enter a display name."}}}
	}
	name, fields := validateDisplayName(*req.DisplayName.Value)
	var lang *string
	if req.PreferredLanguage.Set && req.PreferredLanguage.Value != nil {
		trimmed := strings.TrimSpace(*req.PreferredLanguage.Value)
		if trimmed != "" {
			if len(trimmed) > 35 {
				fields = append(fields, utils.FieldError{Field: "preferred_language", Reason: "Language tag is too long."})
			} else {
				lang = &trimmed
			}
		}
	}
	prefsBytes := []byte("{}")
	if req.Preferences.Set && !req.Preferences.Null {
		b, pFields := validatePreferences(req.Preferences.Value)
		fields = append(fields, pFields...)
		prefsBytes = b
	}
	if len(fields) > 0 {
		return nil, &ValidationError{Fields: fields}
	}

	avatarSet := false
	var avatarKey *string
	if req.AvatarUploadToken.Set {
		avatarSet = true
		if req.AvatarUploadToken.Value != nil {
			key, err := s.verifyAvatarUpload(ctx, userID, *req.AvatarUploadToken.Value)
			if err != nil {
				return nil, err
			}
			avatarKey = &key
		}
	}

	existing, err := s.q.GetProfile(ctx, userID)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, fmt.Errorf("load profile for onboarding: %w", err)
	}

	updated, err := s.q.UpdateOnboarding(ctx, repository.UpdateOnboardingParams{
		UserID:            userID,
		DisplayName:       &name,
		PreferredLanguage: lang,
		Preferences:       prefsBytes,
		Column5:           avatarSet,
		AvatarKey:         avatarKey,
	})
	if err != nil {
		return nil, fmt.Errorf("update onboarding: %w", err)
	}
	return s.toResponse(ctx, updated.UserID, existing.Email, updated.DisplayName, updated.AvatarKey, updated.PreferredLanguage, updated.Preferences, updated.OnboardingCompleted, updated.UpdatedAt)
}

func (s *Service) UpdateProfile(ctx context.Context, userID uuid.UUID, req ProfilePatchRequest) (*ProfileResponse, error) {
	if !req.DisplayName.Set && !req.PreferredLanguage.Set && !req.Preferences.Set && !req.AvatarUploadToken.Set {
		return nil, &ValidationError{Fields: []utils.FieldError{{Field: "body", Reason: "Provide at least one field to update."}}}
	}

	var fields []utils.FieldError
	var namePtr *string
	if req.DisplayName.Set {
		if req.DisplayName.Value == nil {
			fields = append(fields, utils.FieldError{Field: "display_name", Reason: "Display name cannot be null."})
		} else {
			n, nf := validateDisplayName(*req.DisplayName.Value)
			fields = append(fields, nf...)
			namePtr = &n
		}
	}
	var langPtr *string
	if req.PreferredLanguage.Set && req.PreferredLanguage.Value != nil {
		trimmed := strings.TrimSpace(*req.PreferredLanguage.Value)
		if trimmed == "" {
			langPtr = nil
		} else if len(trimmed) > 35 {
			fields = append(fields, utils.FieldError{Field: "preferred_language", Reason: "Language tag is too long."})
		} else {
			langPtr = &trimmed
		}
	}
	var prefsBytes []byte
	prefsSet := false
	if req.Preferences.Set {
		prefsSet = true
		if req.Preferences.Null {
			prefsBytes = []byte("{}")
		} else {
			b, pf := validatePreferences(req.Preferences.Value)
			fields = append(fields, pf...)
			prefsBytes = b
		}
	}
	if len(fields) > 0 {
		return nil, &ValidationError{Fields: fields}
	}

	avatarSet := false
	var avatarKey *string
	if req.AvatarUploadToken.Set {
		avatarSet = true
		if req.AvatarUploadToken.Value != nil {
			key, err := s.verifyAvatarUpload(ctx, userID, *req.AvatarUploadToken.Value)
			if err != nil {
				return nil, err
			}
			avatarKey = &key
		}
	}

	existing, err := s.q.GetProfile(ctx, userID)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrNotFound
		}
		return nil, fmt.Errorf("load profile for update: %w", err)
	}

	updated, err := s.q.UpdateProfile(ctx, repository.UpdateProfileParams{
		UserID:            userID,
		Column2:           req.DisplayName.Set,
		DisplayName:       namePtr,
		Column4:           req.PreferredLanguage.Set,
		PreferredLanguage: langPtr,
		Column6:           prefsSet,
		Preferences:       prefsBytes,
		Column8:           avatarSet,
		AvatarKey:         avatarKey,
	})
	if err != nil {
		return nil, fmt.Errorf("update profile: %w", err)
	}
	return s.toResponse(ctx, updated.UserID, existing.Email, updated.DisplayName, updated.AvatarKey, updated.PreferredLanguage, updated.Preferences, updated.OnboardingCompleted, updated.UpdatedAt)
}

func (s *Service) ResetProfile(ctx context.Context, userID uuid.UUID) error {
	return s.q.ResetProfile(ctx, userID)
}

func (s *Service) verifyAvatarUpload(ctx context.Context, userID uuid.UUID, token string) (string, error) {
	receipt, err := s.tokens.VerifyAvatarReceipt(token)
	if err != nil {
		return "", ErrInvalidAvatar
	}
	if receipt.UserID != userID {
		return "", ErrInvalidAvatar
	}
	if !strings.HasPrefix(receipt.ObjectKey, "avatars/"+userID.String()+"/") {
		return "", ErrInvalidAvatar
	}
	data, meta, err := s.storage.GetObject(ctx, receipt.ObjectKey, s.avatarMaxBytes)
	if err != nil {
		if errors.Is(err, s3.ErrObjectNotFound) {
			return "", ErrUploadNotFound
		}
		return "", ErrDependencyUnavail
	}
	if meta.SizeBytes != receipt.SizeBytes || int64(len(data)) != receipt.SizeBytes {
		return "", ErrInvalidAvatar
	}
	if strings.ToLower(strings.TrimSpace(meta.ContentType)) != receipt.MimeType {
		return "", ErrInvalidAvatar
	}
	actualSHA := utils.SHA256Base64(data)
	if actualSHA != receipt.ChecksumSHA256 {
		return "", ErrInvalidAvatar
	}
	if _, format, err := image.DecodeConfig(bytes.NewReader(data)); err != nil {
		return "", ErrInvalidAvatar
	} else {
		expectedFormat := ""
		switch receipt.MimeType {
		case "image/png":
			expectedFormat = "png"
		case "image/jpeg":
			expectedFormat = "jpeg"
		case "image/webp":
			expectedFormat = "webp"
		}
		if format != expectedFormat {
			return "", ErrInvalidAvatar
		}
	}
	return receipt.ObjectKey, nil
}

func (s *Service) toResponse(ctx context.Context, userID uuid.UUID, email string, displayName, avatarKey, lang *string, prefsRaw []byte, onboardingCompleted bool, updatedAt time.Time) (*ProfileResponse, error) {
	prefs := map[string]any{}
	if len(prefsRaw) > 0 {
		_ = json.Unmarshal(prefsRaw, &prefs)
	}
	var avatarURL *string
	if avatarKey != nil && *avatarKey != "" {
		if signed, err := s.storage.PresignGetObject(ctx, *avatarKey, s.avatarReadURLTTL); err == nil {
			avatarURL = &signed
		}
	}
	return &ProfileResponse{
		UserID:            userID,
		Email:             email,
		DisplayName:       displayName,
		PreferredLanguage: lang,
		Preferences:       prefs,
		AvatarURL:         avatarURL,
		Onboarding:        !onboardingCompleted,
		UpdatedAt:         updatedAt.UTC(),
	}, nil
}

func validateDisplayName(raw string) (string, []utils.FieldError) {
	name := strings.TrimSpace(raw)
	n := utf8.RuneCountInString(name)
	if n < 1 || n > 80 {
		return "", []utils.FieldError{{Field: "display_name", Reason: "Display name must be 1 to 80 characters."}}
	}
	return name, nil
}

func validatePreferences(raw json.RawMessage) ([]byte, []utils.FieldError) {
	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil || m == nil {
		return nil, []utils.FieldError{{Field: "preferences", Reason: "Preferences must be a JSON object."}}
	}
	allowed := map[string]bool{"depth": true, "pace": true, "examples": true}
	var fields []utils.FieldError
	for k, v := range m {
		if !allowed[k] {
			fields = append(fields, utils.FieldError{Field: "preferences." + k, Reason: "Unsupported preference key."})
			continue
		}
		if _, ok := v.(string); !ok {
			fields = append(fields, utils.FieldError{Field: "preferences." + k, Reason: "Preference value must be a string."})
		}
	}
	if len(fields) > 0 {
		return nil, fields
	}
	out, _ := json.Marshal(m)
	return out, nil
}
