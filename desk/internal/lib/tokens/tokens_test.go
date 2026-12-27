package tokens

import (
	"crypto/ed25519"
	"crypto/rand"
	"testing"
	"time"

	"github.com/google/uuid"
)

func newTestManager(t *testing.T) *Manager {
	t.Helper()
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatalf("generate ed25519 key: %v", err)
	}
	return NewManager(Params{
		AccessSecret:  "01234567890123456789012345678901",
		AvatarSecret:  "abcdefghijklmnopqrstuvwxyz012345",
		VoicePrivKey:  priv,
		VoicePubKey:   pub,
		Issuer:        "samebench-desk",
		VoiceAudience: "samebench-tutor",
		AccessTTL:     24 * time.Hour,
	})
}

func TestAccessAndVoiceTokenIsolation(t *testing.T) {
	m := newTestManager(t)
	uid, sid, wid, sessID, grantID := uuid.New(), uuid.New(), uuid.New(), uuid.New(), uuid.New()

	accessTok, expIn, err := m.SignAccessToken(uid, sid)
	if err != nil {
		t.Fatalf("sign access token: %v", err)
	}
	if expIn != 86400 {
		t.Fatalf("expected 86400s TTL, got %d", expIn)
	}
	claims, err := m.VerifyAccessToken(accessTok)
	if err != nil || claims.Subject != uid.String() || claims.SessionID != sid.String() {
		t.Fatalf("verify access token failed: %v", err)
	}

	voiceTok, err := m.SignVoiceJoinToken(uid, wid, sessID, grantID, time.Now().UTC().Add(60*time.Second))
	if err != nil {
		t.Fatalf("sign voice token: %v", err)
	}
	vclaims, err := m.VerifyVoiceJoinToken(voiceTok)
	if err != nil || vclaims.SessionID != sessID.String() || vclaims.WorkspaceID != wid.String() || vclaims.ID != grantID.String() {
		t.Fatalf("verify voice token failed: %v", err)
	}

	// Cross-token rejection: voice token must NOT validate as Desk access token and vice versa.
	if _, err := m.VerifyAccessToken(voiceTok); err == nil {
		t.Fatal("voice token must not verify as access token")
	}
	if _, err := m.VerifyVoiceJoinToken(accessTok); err == nil {
		t.Fatal("access token must not verify as voice token")
	}
}

func TestAvatarReceiptValidationAndExpiry(t *testing.T) {
	m := newTestManager(t)
	uid := uuid.New()

	valid, err := m.SignAvatarReceipt(AvatarReceipt{
		UserID:         uid,
		ObjectKey:      "avatars/" + uid.String() + "/test.png",
		MimeType:       "image/png",
		SizeBytes:      1234,
		ChecksumSHA256: "abc=",
		ExpiresAt:      time.Now().UTC().Add(5 * time.Minute),
	})
	if err != nil {
		t.Fatalf("sign receipt: %v", err)
	}
	got, err := m.VerifyAvatarReceipt(valid)
	if err != nil || got.UserID != uid {
		t.Fatalf("verify valid receipt failed: %v", err)
	}

	// Tampered token must fail.
	if _, err := m.VerifyAvatarReceipt(valid + "x"); err == nil {
		t.Fatal("tampered receipt must fail verification")
	}

	// Expired token must fail.
	expired, _ := m.SignAvatarReceipt(AvatarReceipt{
		UserID:         uid,
		ObjectKey:      "avatars/" + uid.String() + "/old.png",
		MimeType:       "image/png",
		SizeBytes:      1234,
		ChecksumSHA256: "abc=",
		ExpiresAt:      time.Now().UTC().Add(-1 * time.Second),
	})
	if _, err := m.VerifyAvatarReceipt(expired); err == nil {
		t.Fatal("expired receipt must fail verification")
	}
}
