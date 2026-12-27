package utils

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"
	"github.com/google/uuid"
)

const DefaultJSONBodyLimit = 1 << 20 // 1 MiB

var (
	ErrUnsupportedMediaType = errors.New("unsupported media type")
	ErrBodyTooLarge         = errors.New("request body too large")
	ErrMalformedJSON        = errors.New("malformed json")
	ErrUnknownField         = errors.New("unknown json field")
)

// DecodeStrictJSON enforces application/json, bounds body size, rejects unknown fields and trailing data.
// Returns the raw bytes (useful for idempotency fingerprinting) along with any typed decode error.
func DecodeStrictJSON(w http.ResponseWriter, r *http.Request, dst any, maxBytes int64) ([]byte, error) {
	if maxBytes <= 0 {
		maxBytes = DefaultJSONBodyLimit
	}
	ct := r.Header.Get("Content-Type")
	mediaType, _, err := mime.ParseMediaType(ct)
	if err != nil || mediaType != "application/json" {
		return nil, ErrUnsupportedMediaType
	}
	r.Body = http.MaxBytesReader(w, r.Body, maxBytes)
	raw, err := io.ReadAll(r.Body)
	if err != nil {
		var maxErr *http.MaxBytesError
		if errors.As(err, &maxErr) {
			return nil, ErrBodyTooLarge
		}
		return nil, ErrMalformedJSON
	}
	if len(bytes.TrimSpace(raw)) == 0 {
		return nil, ErrMalformedJSON
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(dst); err != nil {
		if strings.Contains(err.Error(), "unknown field") {
			return raw, ErrUnknownField
		}
		return raw, ErrMalformedJSON
	}
	var trailing any
	if err := dec.Decode(&trailing); err != io.EOF {
		return raw, ErrMalformedJSON
	}
	return raw, nil
}

// WriteDecodeError maps DecodeStrictJSON errors to the Desk HTTP envelope.
func WriteDecodeError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, ErrUnsupportedMediaType):
		Error(w, http.StatusUnsupportedMediaType, "UNSUPPORTED_MEDIA_TYPE", "Content-Type must be application/json.")
	case errors.Is(err, ErrBodyTooLarge):
		Error(w, http.StatusRequestEntityTooLarge, "TOO_LARGE", "Request body exceeds the allowed size.")
	case errors.Is(err, ErrUnknownField):
		Error(w, http.StatusUnprocessableEntity, "VALIDATION_FAILED", "Request contains an unsupported field.")
	default:
		Error(w, http.StatusBadRequest, "BAD_REQUEST", "Malformed JSON request body.")
	}
}

// ParseUUIDParam extracts and validates a UUID route parameter.
func ParseUUIDParam(r *http.Request, name string) (uuid.UUID, bool) {
	raw := strings.TrimSpace(chi.URLParam(r, name))
	id, err := uuid.Parse(raw)
	if err != nil {
		return uuid.Nil, false
	}
	return id, true
}

// ParseIdempotencyKey requires a valid UUID Idempotency-Key header.
func ParseIdempotencyKey(r *http.Request) (uuid.UUID, bool) {
	raw := strings.TrimSpace(r.Header.Get("Idempotency-Key"))
	if raw == "" {
		return uuid.Nil, false
	}
	id, err := uuid.Parse(raw)
	if err != nil {
		return uuid.Nil, false
	}
	return id, true
}

// ParseLimit parses the optional ?limit= query param in [1, 100], defaulting to 20.
func ParseLimit(r *http.Request) (int, bool) {
	raw := strings.TrimSpace(r.URL.Query().Get("limit"))
	if raw == "" {
		return 20, true
	}
	n, err := strconv.Atoi(raw)
	if err != nil || n < 1 || n > 100 {
		return 0, false
	}
	return n, true
}

// OptionalStringPatch distinguishes omitted JSON fields, explicit null, and provided strings.
type OptionalStringPatch struct {
	Set   bool
	Value *string
}

func (p *OptionalStringPatch) UnmarshalJSON(data []byte) error {
	p.Set = true
	if bytes.Equal(bytes.TrimSpace(data), []byte("null")) {
		p.Value = nil
		return nil
	}
	var s string
	if err := json.Unmarshal(data, &s); err != nil {
		return err
	}
	p.Value = &s
	return nil
}

// OptionalRawPatch distinguishes omitted JSON fields, explicit null, and provided JSON values.
type OptionalRawPatch struct {
	Set   bool
	Null  bool
	Value json.RawMessage
}

func (p *OptionalRawPatch) UnmarshalJSON(data []byte) error {
	p.Set = true
	trimmed := bytes.TrimSpace(data)
	if bytes.Equal(trimmed, []byte("null")) {
		p.Null = true
		p.Value = nil
		return nil
	}
	p.Value = append(json.RawMessage(nil), trimmed...)
	return nil
}

// CanonicalJSONHash returns a deterministic SHA-256 hex digest of a JSON body (or raw bytes fallback).
func CanonicalJSONHash(raw []byte) string {
	var normalized any
	if err := json.Unmarshal(raw, &normalized); err == nil {
		if b, err := json.Marshal(normalized); err == nil {
			return SHA256Hex(b)
		}
	}
	return SHA256Hex(raw)
}
