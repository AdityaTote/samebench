package utils

import (
	"testing"
	"time"

	"github.com/google/uuid"
)

func TestPasswordHashing(t *testing.T) {
	hash, err := HashPassword("a-strong-passphrase-123")
	if err != nil {
		t.Fatalf("hash password: %v", err)
	}
	if !VerifyPassword("a-strong-passphrase-123", hash) {
		t.Fatal("expected correct password to verify")
	}
	if VerifyPassword("wrong-passphrase", hash) {
		t.Fatal("expected wrong password to fail")
	}
	if VerifyPassword("a-strong-passphrase-123", "not-a-hash") {
		t.Fatal("expected malformed hash to fail")
	}
}

func TestCursorOwnerAndCollectionBinding(t *testing.T) {
	secret := []byte("01234567890123456789012345678901")
	ownerA := uuid.New()
	ownerB := uuid.New()
	itemID := uuid.New()
	now := time.Now().UTC().Truncate(time.Microsecond)

	tok := EncodeCursor(secret, CursorPayload{
		OwnerID:    ownerA,
		Collection: "workspaces",
		Filter:     "",
		Timestamp:  now,
		ID:         itemID,
	})

	decoded, err := DecodeCursor(secret, tok, ownerA, "workspaces", "")
	if err != nil {
		t.Fatalf("decode valid cursor: %v", err)
	}
	if decoded.ID != itemID || !decoded.Timestamp.Equal(now) {
		t.Fatalf("decoded cursor mismatch: %+v", decoded)
	}

	if _, err := DecodeCursor(secret, tok, ownerB, "workspaces", ""); err == nil {
		t.Fatal("cursor from ownerA must be rejected for ownerB")
	}
	if _, err := DecodeCursor(secret, tok, ownerA, "sources", ""); err == nil {
		t.Fatal("cursor for workspaces must be rejected for sources")
	}
	if _, err := DecodeCursor(secret, tok, ownerA, "workspaces", "extra"); err == nil {
		t.Fatal("cursor with mismatched filter must be rejected")
	}
}

func TestSHA256Base64Validation(t *testing.T) {
	valid := SHA256Base64([]byte("hello"))
	if !IsValidSHA256Base64(valid) {
		t.Fatalf("expected valid digest %q to pass", valid)
	}
	if IsValidSHA256Base64("not-base64!!!") || IsValidSHA256Base64("YWJj") {
		t.Fatal("expected invalid checksums to fail")
	}
}
