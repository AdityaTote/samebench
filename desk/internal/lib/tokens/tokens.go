package tokens

import (
	"crypto/ed25519"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/golang-jwt/jwt/v5"
	"github.com/google/uuid"
)

const (
	AccessTokenType = "access+jwt"
	VoiceTokenType  = "voice+jwt"
	VoiceScope      = "voice:join"
)

var (
	ErrInvalidToken   = errors.New("invalid token")
	ErrExpiredReceipt = errors.New("receipt expired")
)

type Manager struct {
	accessSecret   []byte
	avatarSecret   []byte
	voicePrivKey   ed25519.PrivateKey
	voicePubKey    ed25519.PublicKey
	deskIssuer     string
	voiceAudience  string
	accessTTL      time.Duration
	defaultGrantTT time.Duration
}

type Params struct {
	AccessSecret  string
	AvatarSecret  string
	VoicePrivKey  ed25519.PrivateKey
	VoicePubKey   ed25519.PublicKey
	Issuer        string
	VoiceAudience string
	AccessTTL     time.Duration
}

func NewManager(p Params) *Manager {
	return &Manager{
		accessSecret:  []byte(p.AccessSecret),
		avatarSecret:  []byte(p.AvatarSecret),
		voicePrivKey:  p.VoicePrivKey,
		voicePubKey:   p.VoicePubKey,
		deskIssuer:    p.Issuer,
		voiceAudience: p.VoiceAudience,
		accessTTL:     p.AccessTTL,
	}
}

type AccessClaims struct {
	SessionID string `json:"sid"`
	jwt.RegisteredClaims
}

type VoiceClaims struct {
	WorkspaceID string `json:"workspace_id"`
	SessionID   string `json:"session_id"`
	Scope       string `json:"scope"`
	jwt.RegisteredClaims
}

type AvatarReceipt struct {
	UserID         uuid.UUID `json:"uid"`
	ObjectKey      string    `json:"key"`
	MimeType       string    `json:"mime"`
	SizeBytes      int64     `json:"size"`
	ChecksumSHA256 string    `json:"sha256"`
	ExpiresAt      time.Time `json:"exp"`
}

func (m *Manager) SignAccessToken(userID, authSessionID uuid.UUID) (tokenStr string, expiresIn int, err error) {
	now := time.Now().UTC()
	exp := now.Add(m.accessTTL)
	claims := AccessClaims{
		SessionID: authSessionID.String(),
		RegisteredClaims: jwt.RegisteredClaims{
			Issuer:    m.deskIssuer,
			Subject:   userID.String(),
			Audience:  jwt.ClaimStrings{m.deskIssuer},
			ID:        uuid.NewString(),
			IssuedAt:  jwt.NewNumericDate(now),
			ExpiresAt: jwt.NewNumericDate(exp),
		},
	}
	tok := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	tok.Header["typ"] = AccessTokenType
	signed, err := tok.SignedString(m.accessSecret)
	if err != nil {
		return "", 0, fmt.Errorf("sign access token: %w", err)
	}
	return signed, int(m.accessTTL.Seconds()), nil
}

func (m *Manager) VerifyAccessToken(raw string) (*AccessClaims, error) {
	claims := &AccessClaims{}
	tok, err := jwt.ParseWithClaims(raw, claims, func(t *jwt.Token) (any, error) {
		if t.Method.Alg() != jwt.SigningMethodHS256.Alg() {
			return nil, ErrInvalidToken
		}
		if typ, _ := t.Header["typ"].(string); typ != AccessTokenType {
			return nil, ErrInvalidToken
		}
		return m.accessSecret, nil
	}, jwt.WithIssuer(m.deskIssuer), jwt.WithAudience(m.deskIssuer), jwt.WithExpirationRequired())
	if err != nil || !tok.Valid {
		return nil, ErrInvalidToken
	}
	return claims, nil
}

func (m *Manager) SignVoiceJoinToken(userID, workspaceID, sessionID, grantID uuid.UUID, expiresAt time.Time) (string, error) {
	now := time.Now().UTC()
	claims := VoiceClaims{
		WorkspaceID: workspaceID.String(),
		SessionID:   sessionID.String(),
		Scope:       VoiceScope,
		RegisteredClaims: jwt.RegisteredClaims{
			Issuer:    m.deskIssuer,
			Subject:   userID.String(),
			Audience:  jwt.ClaimStrings{m.voiceAudience},
			ID:        grantID.String(),
			IssuedAt:  jwt.NewNumericDate(now),
			ExpiresAt: jwt.NewNumericDate(expiresAt.UTC()),
		},
	}
	tok := jwt.NewWithClaims(jwt.SigningMethodEdDSA, claims)
	tok.Header["typ"] = VoiceTokenType
	signed, err := tok.SignedString(m.voicePrivKey)
	if err != nil {
		return "", fmt.Errorf("sign voice join token: %w", err)
	}
	return signed, nil
}

// VerifyVoiceJoinToken is provided for tests and contract verification.
func (m *Manager) VerifyVoiceJoinToken(raw string) (*VoiceClaims, error) {
	claims := &VoiceClaims{}
	tok, err := jwt.ParseWithClaims(raw, claims, func(t *jwt.Token) (any, error) {
		if t.Method.Alg() != jwt.SigningMethodEdDSA.Alg() {
			return nil, ErrInvalidToken
		}
		if typ, _ := t.Header["typ"].(string); typ != VoiceTokenType {
			return nil, ErrInvalidToken
		}
		return m.voicePubKey, nil
	}, jwt.WithIssuer(m.deskIssuer), jwt.WithAudience(m.voiceAudience), jwt.WithExpirationRequired())
	if err != nil || !tok.Valid || claims.Scope != VoiceScope {
		return nil, ErrInvalidToken
	}
	return claims, nil
}

func (m *Manager) SignAvatarReceipt(r AvatarReceipt) (string, error) {
	payload, err := json.Marshal(r)
	if err != nil {
		return "", fmt.Errorf("marshal avatar receipt: %w", err)
	}
	mac := hmac.New(sha256.New, m.avatarSecret)
	mac.Write(payload)
	sig := mac.Sum(nil)
	return base64.RawURLEncoding.EncodeToString(payload) + "." + base64.RawURLEncoding.EncodeToString(sig), nil
}

func (m *Manager) VerifyAvatarReceipt(token string) (*AvatarReceipt, error) {
	parts := strings.Split(strings.TrimSpace(token), ".")
	if len(parts) != 2 {
		return nil, ErrInvalidToken
	}
	payload, err := base64.RawURLEncoding.DecodeString(parts[0])
	if err != nil {
		return nil, ErrInvalidToken
	}
	sig, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return nil, ErrInvalidToken
	}
	mac := hmac.New(sha256.New, m.avatarSecret)
	mac.Write(payload)
	if !hmac.Equal(sig, mac.Sum(nil)) {
		return nil, ErrInvalidToken
	}
	var r AvatarReceipt
	if err := json.Unmarshal(payload, &r); err != nil {
		return nil, ErrInvalidToken
	}
	if r.UserID == uuid.Nil || r.ObjectKey == "" || r.MimeType == "" || r.SizeBytes <= 0 || r.ChecksumSHA256 == "" {
		return nil, ErrInvalidToken
	}
	if time.Now().UTC().After(r.ExpiresAt) {
		return nil, ErrExpiredReceipt
	}
	return &r, nil
}
