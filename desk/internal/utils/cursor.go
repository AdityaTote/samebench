package utils

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"strings"
	"time"

	"github.com/google/uuid"
)

var ErrInvalidCursor = errors.New("invalid cursor")

type CursorPayload struct {
	OwnerID    uuid.UUID `json:"o"`
	Collection string    `json:"c"`
	Filter     string    `json:"f,omitempty"`
	Timestamp  time.Time `json:"t,omitempty"`
	ID         uuid.UUID `json:"i,omitempty"`
	Seq        int64     `json:"s,omitempty"`
}

func EncodeCursor(secret []byte, p CursorPayload) string {
	raw, _ := json.Marshal(p)
	mac := hmac.New(sha256.New, secret)
	mac.Write(raw)
	sig := mac.Sum(nil)
	return base64.RawURLEncoding.EncodeToString(raw) + "." + base64.RawURLEncoding.EncodeToString(sig)
}

func DecodeCursor(secret []byte, token string, ownerID uuid.UUID, collection, filter string) (*CursorPayload, error) {
	parts := strings.Split(token, ".")
	if len(parts) != 2 {
		return nil, ErrInvalidCursor
	}
	raw, err := base64.RawURLEncoding.DecodeString(parts[0])
	if err != nil {
		return nil, ErrInvalidCursor
	}
	sig, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return nil, ErrInvalidCursor
	}
	mac := hmac.New(sha256.New, secret)
	mac.Write(raw)
	if !hmac.Equal(sig, mac.Sum(nil)) {
		return nil, ErrInvalidCursor
	}
	var p CursorPayload
	if err := json.Unmarshal(raw, &p); err != nil {
		return nil, ErrInvalidCursor
	}
	if p.OwnerID != ownerID || p.Collection != collection || p.Filter != filter {
		return nil, ErrInvalidCursor
	}
	return &p, nil
}
