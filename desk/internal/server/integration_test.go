package server_test

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/json"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"desk/internal/config"
	"desk/internal/database"
	"desk/internal/lib/oauth"
	"desk/internal/lib/rabbitmq"
	"desk/internal/lib/s3"
	"desk/internal/lib/tokens"
	"desk/internal/server"
	"desk/internal/service"
	"desk/internal/utils"

	"github.com/google/uuid"
	amqp "github.com/rabbitmq/amqp091-go"
)

type apiEnvelope struct {
	Status  string          `json:"status"`
	Message string          `json:"message"`
	Data    json.RawMessage `json:"data"`
}

func envOr(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func makeTestPNG(t *testing.T) []byte {
	t.Helper()
	img := image.NewRGBA(image.Rect(0, 0, 4, 4))
	img.Set(0, 0, color.RGBA{R: 255, G: 0, B: 0, A: 255})
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		t.Fatalf("encode png: %v", err)
	}
	return buf.Bytes()
}

func TestDeskIntegration(t *testing.T) {
	if os.Getenv("DESK_INTEGRATION") != "1" {
		t.Skip("set DESK_INTEGRATION=1 with Compose services running")
	}

	ctx := context.Background()
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatalf("ed25519 key: %v", err)
	}

	cfg := &config.Config{
		AppEnv:                     "test",
		CookieSecure:               false,
		AllowedOriginsList:         []string{"http://localhost:3000"},
		DatabaseHost:               envOr("DATABASE_HOST", "127.0.0.1"),
		DatabasePort:               envOr("DATABASE_PORT", "5432"),
		DatabaseName:               envOr("DATABASE_NAME", "samebench"),
		DatabaseUser:               envOr("DATABASE_USER", "samebench"),
		DatabasePassword:           envOr("DATABASE_PASSWORD", "samebench_dev"),
		DatabaseSSLMode:            "disable",
		DatabasePingTimeout:        5,
		RabbitMQURI:                envOr("RABBITMQ_URI", "amqp://samebench:samebench_dev@127.0.0.1:5672/"),
		RabbitMQWorkExchange:       "samebench.work",
		RabbitMQEventsExchange:     "samebench.events",
		RabbitMQIngestQueue:        "ingest.work.v1",
		RabbitMQIngestRouteKey:     "source.ingestion.v1",
		OutboxPollIntervalMS:       1000,
		OutboxBatchSize:            20,
		OutboxLeaseSeconds:         30,
		AwsRegion:                  "us-east-1",
		AwsAccessKey:               envOr("AWS_ACCESS_KEY", "samebench"),
		AwsSecretKey:               envOr("AWS_SECRET_KEY", "samebench_dev_secret"),
		AwsBucketName:              envOr("AWS_S3_BUCKET_NAME", "samebench-test"),
		AwsS3Endpoint:              envOr("AWS_S3_ENDPOINT", "http://127.0.0.1:9000"),
		AwsUsePathStyle:            true,
		SourceMaxBytes:             50 << 20,
		AvatarMaxBytes:             5 << 20,
		UploadURLTTLSeconds:        600,
		AvatarReadURLTTLSecs:       300,
		PasteMaxChars:              100000,
		PasteInlineMaxBytes:        8192,
		EmbeddingProfile:           "multilingual-e5-base:768:search:v1",
		VoiceSigningIssuer:         "samebench-desk",
		VoiceSigningAudience:       "samebench-tutor",
		TutorSignalingURL:          "http://localhost:8090/signaling",
		SessionSetupTimeoutSeconds: 90,
		SessionGrantTTLSeconds:     60,
		AuthAccessTTLSeconds:       86400,
		AuthRefreshTTLSeconds:      2592000,
		OAuthTxTTLSeconds:          600,
		AccessTokenSecret:          "01234567890123456789012345678901",
		AvatarReceiptSecret:        "abcdefghijklmnopqrstuvwxyz012345",
		AllowedSourceMIMEMap: map[string]struct{}{
			"application/pdf": {},
			"text/plain":      {},
			"image/png":       {},
		},
		VoicePrivateKey: priv,
		VoicePublicKey:  pub,
		CursorSecret:    []byte("01234567890123456789012345678901"),
	}

	db, err := database.New(ctx, database.Params{
		Host:        cfg.DatabaseHost,
		Port:        cfg.DatabasePort,
		Name:        cfg.DatabaseName,
		User:        cfg.DatabaseUser,
		Password:    cfg.DatabasePassword,
		SSLMode:     cfg.DatabaseSSLMode,
		PingTimeout: 5 * time.Second,
	})
	if err != nil {
		t.Fatalf("connect db: %v", err)
	}
	defer db.Close()

	storage, err := s3.New(ctx, s3.Params{
		Region:       cfg.AwsRegion,
		AccessKey:    cfg.AwsAccessKey,
		SecretKey:    cfg.AwsSecretKey,
		Bucket:       cfg.AwsBucketName,
		Endpoint:     cfg.AwsS3Endpoint,
		UsePathStyle: cfg.AwsUsePathStyle,
	})
	if err != nil {
		t.Fatalf("init s3: %v", err)
	}
	if err := storage.EnsureBucket(ctx); err != nil {
		t.Fatalf("ensure bucket: %v", err)
	}

	broker, err := rabbitmq.New(rabbitmq.Config{
		URI:            cfg.RabbitMQURI,
		WorkExchange:   cfg.RabbitMQWorkExchange,
		EventsExchange: cfg.RabbitMQEventsExchange,
		IngestQueue:    cfg.RabbitMQIngestQueue,
		IngestRouteKey: cfg.RabbitMQIngestRouteKey,
	})
	if err != nil {
		t.Fatalf("init rabbitmq: %v", err)
	}
	defer broker.Close()

	// Purge queue so we assert exact messages from this test run.
	if conn, err := amqp.Dial(cfg.RabbitMQURI); err == nil {
		if ch, err := conn.Channel(); err == nil {
			_, _ = ch.QueuePurge(cfg.RabbitMQIngestQueue, false)
			_ = ch.Close()
		}
		_ = conn.Close()
	}

	tokenMgr := tokens.NewManager(tokens.Params{
		AccessSecret:  cfg.AccessTokenSecret,
		AvatarSecret:  cfg.AvatarReceiptSecret,
		VoicePrivKey:  cfg.VoicePrivateKey,
		VoicePubKey:   cfg.VoicePublicKey,
		Issuer:        cfg.VoiceSigningIssuer,
		VoiceAudience: cfg.VoiceSigningAudience,
		AccessTTL:     cfg.AuthAccessTTL(),
	})

	googleClient := oauth.NewGoogleClient(oauth.GoogleParams{
		ClientID:     "test-client",
		ClientSecret: "test-secret",
		RedirectURI:  "http://localhost:3000/auth/google/callback",
	})

	logger := slog.New(slog.NewJSONHandler(io.Discard, nil))
	router := server.NewRouter(server.Dependencies{
		Config:   cfg,
		Pool:     db.Pool,
		Storage:  storage,
		Broker:   broker,
		Google:   googleClient,
		Tokens:   tokenMgr,
		Logger:   logger,
		DBPinger: db,
	})
	ts := httptest.NewServer(router)
	defer ts.Close()

	doReq := func(method, path string, body any, headers map[string]string, cookies ...*http.Cookie) (*http.Response, apiEnvelope) {
		t.Helper()
		var reader io.Reader
		if body != nil {
			b, err := json.Marshal(body)
			if err != nil {
				t.Fatalf("marshal body: %v", err)
			}
			reader = bytes.NewReader(b)
		}
		req, err := http.NewRequest(method, ts.URL+path, reader)
		if err != nil {
			t.Fatalf("new req: %v", err)
		}
		if body != nil {
			req.Header.Set("Content-Type", "application/json")
		}
		for k, v := range headers {
			req.Header.Set(k, v)
		}
		for _, c := range cookies {
			req.AddCookie(c)
		}
		res, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatalf("%s %s failed: %v", method, path, err)
		}
		raw, _ := io.ReadAll(res.Body)
		_ = res.Body.Close()
		var env apiEnvelope
		if err := json.Unmarshal(raw, &env); err != nil {
			t.Fatalf("%s %s non-JSON response (%d): %s", method, path, res.StatusCode, string(raw))
		}
		return res, env
	}

	// 1. Health & readiness
	res, env := doReq("GET", "/api/health", nil, nil)
	if res.StatusCode != 200 || env.Status != "success" {
		t.Fatalf("health failed: %d %+v", res.StatusCode, env)
	}
	res, env = doReq("GET", "/api/ready", nil, nil)
	if res.StatusCode != 200 || env.Status != "success" {
		t.Fatalf("ready failed: %d %+v", res.StatusCode, env)
	}

	// 2. Auth signup (User A and User B), origin check, refresh rotation, logout
	suffix := uuid.NewString()[:8]
	emailA := fmt.Sprintf("alice-%s@example.com", suffix)
	emailB := fmt.Sprintf("bob-%s@example.com", suffix)
	pw := "a-very-strong-passphrase"

	res, _ = doReq("POST", "/api/v1/auth/credential/signup", map[string]string{"email": emailA, "password": pw}, map[string]string{"Origin": "https://evil.example.com"})
	if res.StatusCode != 403 {
		t.Fatalf("expected 403 INVALID_ORIGIN, got %d", res.StatusCode)
	}

	res, env = doReq("POST", "/api/v1/auth/credential/signup", map[string]string{"email": emailA, "password": pw}, map[string]string{"Origin": "http://localhost:3000"})
	if res.StatusCode != 201 {
		t.Fatalf("signup A failed: %d %s", res.StatusCode, env.Message)
	}
	var authA struct {
		UserID      uuid.UUID `json:"user_id"`
		Onboarding  bool      `json:"onboarding"`
		AccessToken string    `json:"access_token"`
	}
	_ = json.Unmarshal(env.Data, &authA)
	if !authA.Onboarding {
		t.Fatal("new user should require onboarding")
	}
	var refreshCookieA *http.Cookie
	for _, c := range res.Cookies() {
		if c.Name == cfg.RefreshCookieName() {
			refreshCookieA = c
		}
	}
	if refreshCookieA == nil {
		t.Fatal("missing refresh cookie on signup")
	}

	// Duplicate email -> 409
	res, _ = doReq("POST", "/api/v1/auth/credential/signup", map[string]string{"email": emailA, "password": pw}, map[string]string{"Origin": "http://localhost:3000"})
	if res.StatusCode != 409 {
		t.Fatalf("expected 409 ACCOUNT_EXISTS, got %d", res.StatusCode)
	}

	// Signin B
	res, env = doReq("POST", "/api/v1/auth/credential/signup", map[string]string{"email": emailB, "password": pw}, map[string]string{"Origin": "http://localhost:3000"})
	if res.StatusCode != 201 {
		t.Fatalf("signup B failed: %d", res.StatusCode)
	}
	var authB struct {
		UserID      uuid.UUID `json:"user_id"`
		AccessToken string    `json:"access_token"`
	}
	_ = json.Unmarshal(env.Data, &authB)

	hdrA := map[string]string{"Authorization": "Bearer " + authA.AccessToken, "Origin": "http://localhost:3000"}
	hdrB := map[string]string{"Authorization": "Bearer " + authB.AccessToken, "Origin": "http://localhost:3000"}

	// Refresh rotates cookie; old cookie fails
	res, env = doReq("POST", "/api/v1/auth/refresh", nil, map[string]string{"Origin": "http://localhost:3000"}, refreshCookieA)
	if res.StatusCode != 200 {
		t.Fatalf("refresh failed: %d %s", res.StatusCode, string(env.Data))
	}
	var refreshed struct {
		AccessToken string `json:"access_token"`
	}
	_ = json.Unmarshal(env.Data, &refreshed)
	hdrA["Authorization"] = "Bearer " + refreshed.AccessToken
	res, _ = doReq("POST", "/api/v1/auth/refresh", nil, map[string]string{"Origin": "http://localhost:3000"}, refreshCookieA)
	if res.StatusCode != 401 {
		t.Fatalf("reusing rotated refresh cookie must fail 401, got %d", res.StatusCode)
	}

	// 3. OAuth signin state submitted to link callback must be rejected (AC #10)
	res, env = doReq("GET", "/api/v1/auth/oauth/google", nil, nil)
	if res.StatusCode != 200 {
		t.Fatalf("google start failed: %d %s", res.StatusCode, string(env.Data))
	}
	var oauthStart struct {
		URL string `json:"url"`
	}
	_ = json.Unmarshal(env.Data, &oauthStart)
	var oauthCookie *http.Cookie
	for _, c := range res.Cookies() {
		if c.Name == cfg.OAuthCookieName() {
			oauthCookie = c
		}
	}
	idx := strings.Index(oauthStart.URL, "state=")
	statePart := oauthStart.URL[idx+len("state="):]
	if amp := strings.IndexByte(statePart, '&'); amp >= 0 {
		statePart = statePart[:amp]
	}
	res, _ = doReq("POST", "/api/v1/auth/oauth/google/link/callback", map[string]string{"code": "fake", "state": statePart}, hdrA, oauthCookie)
	if res.StatusCode != 400 {
		t.Fatalf("expected 400 INVALID_OAUTH_STATE when reusing signin state for link, got %d", res.StatusCode)
	}

	// 4. Avatar upload, foreign attach rejection, onboarding & reset (AC #8)
	pngBytes := makeTestPNG(t)
	pngSHA := utils.SHA256Base64(pngBytes)
	res, env = doReq("POST", "/api/v1/profile/avatar/uploads", map[string]any{
		"filename":        "me.png",
		"mime_type":       "image/png",
		"size_bytes":      len(pngBytes),
		"checksum_sha256": pngSHA,
	}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
	if res.StatusCode != 201 {
		t.Fatalf("avatar reserve failed: %d %s", res.StatusCode, string(env.Data))
	}
	var avResp struct {
		Upload            s3.PresignedUpload `json:"upload"`
		AvatarUploadToken string             `json:"avatar_upload_token"`
	}
	_ = json.Unmarshal(env.Data, &avResp)
	putReq, _ := http.NewRequest("PUT", avResp.Upload.URL, bytes.NewReader(pngBytes))
	for k, v := range avResp.Upload.Headers {
		putReq.Header.Set(k, v)
	}
	putRes, err := http.DefaultClient.Do(putReq)
	if err != nil || putRes.StatusCode >= 300 {
		t.Fatalf("minio avatar PUT failed: err=%v code=%v", err, putRes)
	}
	_ = putRes.Body.Close()

	// Foreign account B tries attaching A's avatar receipt -> 422
	res, _ = doReq("PATCH", "/api/v1/profile", map[string]any{"avatar_upload_token": avResp.AvatarUploadToken}, hdrB)
	if res.StatusCode != 422 {
		t.Fatalf("expected 422 INVALID_AVATAR for foreign receipt, got %d", res.StatusCode)
	}
	// Owner A completes onboarding with avatar
	res, env = doReq("PATCH", "/api/v1/onboarding", map[string]any{
		"display_name":        "Alice",
		"preferred_language":  "en-IN",
		"preferences":         map[string]string{"depth": "intermediate"},
		"avatar_upload_token": avResp.AvatarUploadToken,
	}, hdrA)
	if res.StatusCode != 200 {
		t.Fatalf("onboarding failed: %d %s", res.StatusCode, string(env.Data))
	}
	var prof struct {
		Onboarding bool    `json:"onboarding"`
		AvatarURL  *string `json:"avatar_url"`
	}
	_ = json.Unmarshal(env.Data, &prof)
	if prof.Onboarding || prof.AvatarURL == nil {
		t.Fatalf("expected onboarding=false and avatar_url set, got %+v", prof)
	}
	var jobCount int
	_ = db.Pool.QueryRow(ctx, `SELECT count(*) FROM ingestion_jobs`).Scan(&jobCount)
	if jobCount != 0 {
		t.Fatalf("avatar flow must create 0 ingestion jobs, got %d", jobCount)
	}

	// 5. Workspaces + cross-account 404 + forged owner rejected
	res, _ = doReq("POST", "/api/v1/workspaces", map[string]any{"title": "bad", "user_id": authB.UserID}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
	if res.StatusCode != 422 {
		t.Fatalf("forged user_id must be rejected with 422, got %d", res.StatusCode)
	}

	wsKey := uuid.NewString()
	res, env = doReq("POST", "/api/v1/workspaces", map[string]any{"title": "WS1"}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": wsKey})
	if res.StatusCode != 201 {
		t.Fatalf("create ws1 failed: %d %s", res.StatusCode, string(env.Data))
	}
	var ws1 struct {
		WorkspaceID uuid.UUID `json:"workspace_id"`
	}
	_ = json.Unmarshal(env.Data, &ws1)
	res, env = doReq("POST", "/api/v1/workspaces", map[string]any{"title": "WS2"}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
	if res.StatusCode != 201 {
		t.Fatalf("create ws2 failed: %d", res.StatusCode)
	}
	var ws2 struct {
		WorkspaceID uuid.UUID `json:"workspace_id"`
	}
	_ = json.Unmarshal(env.Data, &ws2)

	// Idempotency conflict with changed payload
	res, _ = doReq("POST", "/api/v1/workspaces", map[string]any{"title": "WS1-changed"}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": wsKey})
	if res.StatusCode != 409 {
		t.Fatalf("expected 409 IDEMPOTENCY_CONFLICT, got %d", res.StatusCode)
	}
	// Cross-account 404
	res, _ = doReq("GET", "/api/v1/workspaces/"+ws1.WorkspaceID.String(), nil, hdrB)
	if res.StatusCode != 404 {
		t.Fatalf("expected 404 for foreign workspace, got %d", res.StatusCode)
	}

	// 6. Sources: concurrent upload completion (AC #3) + paste boundaries (AC #9) + outbox relay
	pdfBytes := []byte("%PDF-1.4\nhello samebench test\n")
	pdfSHA := utils.SHA256Base64(pdfBytes)
	res, env = doReq("POST", "/api/v1/workspaces/"+ws1.WorkspaceID.String()+"/sources/uploads", map[string]any{
		"filename":        "Redis.pdf",
		"mime_type":       "application/pdf",
		"size_bytes":      len(pdfBytes),
		"checksum_sha256": pdfSHA,
	}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
	if res.StatusCode != 201 {
		t.Fatalf("reserve source upload failed: %d %s", res.StatusCode, string(env.Data))
	}
	var upResp struct {
		SourceID uuid.UUID          `json:"source_id"`
		Version  int                `json:"version"`
		Upload   s3.PresignedUpload `json:"upload"`
	}
	_ = json.Unmarshal(env.Data, &upResp)
	putReq, _ = http.NewRequest("PUT", upResp.Upload.URL, bytes.NewReader(pdfBytes))
	for k, v := range upResp.Upload.Headers {
		putReq.Header.Set(k, v)
	}
	putRes, err = http.DefaultClient.Do(putReq)
	if err != nil || putRes.StatusCode >= 300 {
		t.Fatalf("minio pdf PUT failed: err=%v res=%v", err, putRes)
	}
	_ = putRes.Body.Close()

	// Concurrent completion
	var wg sync.WaitGroup
	codes := make([]int, 2)
	for i := 0; i < 2; i++ {
		wg.Add(1)
		go func(idx int) {
			defer wg.Done()
			r, _ := doReq("POST", fmt.Sprintf("/api/v1/sources/%s/versions/%d/complete", upResp.SourceID, upResp.Version), nil, hdrA)
			codes[idx] = r.StatusCode
		}(i)
	}
	wg.Wait()
	if !((codes[0] == 202 && codes[1] == 200) || (codes[0] == 200 && codes[1] == 202)) {
		t.Fatalf("expected one 202 and one 200 on concurrent complete, got %v", codes)
	}

	// Paste boundaries: 8192 inline, 8193 S3, blank 422, 100001 413
	p8192 := strings.Repeat("a", 8192)
	res, env = doReq("POST", "/api/v1/workspaces/"+ws1.WorkspaceID.String()+"/sources", map[string]any{"input_kind": "paste", "text": p8192}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
	if res.StatusCode != 202 {
		t.Fatalf("8192 paste failed: %d %s", res.StatusCode, string(env.Data))
	}
	var src8192 struct {
		SourceID uuid.UUID `json:"source_id"`
	}
	_ = json.Unmarshal(env.Data, &src8192)
	var inlinePtr, objPtr *string
	_ = db.Pool.QueryRow(ctx, `SELECT inline_text, object_key FROM source_versions WHERE source_id=$1`, src8192.SourceID).Scan(&inlinePtr, &objPtr)
	if inlinePtr == nil || objPtr != nil {
		t.Fatalf("8192-byte paste must be stored inline only")
	}

	p8193 := strings.Repeat("a", 8193)
	res, env = doReq("POST", "/api/v1/workspaces/"+ws1.WorkspaceID.String()+"/sources", map[string]any{"input_kind": "paste", "text": p8193}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
	if res.StatusCode != 202 {
		t.Fatalf("8193 paste failed: %d %s", res.StatusCode, string(env.Data))
	}
	var src8193 struct {
		SourceID uuid.UUID `json:"source_id"`
	}
	_ = json.Unmarshal(env.Data, &src8193)
	_ = db.Pool.QueryRow(ctx, `SELECT inline_text, object_key FROM source_versions WHERE source_id=$1`, src8193.SourceID).Scan(&inlinePtr, &objPtr)
	if inlinePtr != nil || objPtr == nil {
		t.Fatalf("8193-byte paste must be stored in S3 only")
	}

	res, _ = doReq("POST", "/api/v1/workspaces/"+ws1.WorkspaceID.String()+"/sources", map[string]any{"input_kind": "paste", "text": "   "}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
	if res.StatusCode != 422 {
		t.Fatalf("blank paste must return 422, got %d", res.StatusCode)
	}
	res, _ = doReq("POST", "/api/v1/workspaces/"+ws1.WorkspaceID.String()+"/sources", map[string]any{"input_kind": "paste", "text": strings.Repeat("x", 100001)}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
	if res.StatusCode != 413 {
		t.Fatalf("100001-char paste must return 413, got %d", res.StatusCode)
	}

	// Outbox relay publishes to RabbitMQ
	relay := service.NewOutboxRelay(service.OutboxParams{
		Pool:          db.Pool,
		Publisher:     broker,
		Logger:        logger,
		PollInterval:  time.Second,
		BatchSize:     20,
		LeaseDuration: 30 * time.Second,
		WorkExchange:  cfg.RabbitMQWorkExchange,
	})
	pubCount, err := relay.DispatchOnce(ctx)
	if err != nil || pubCount < 3 {
		t.Fatalf("expected >=3 outbox events published, got %d (err=%v)", pubCount, err)
	}

	// 7. Sessions: NO_READY_SOURCE before ready, then concurrent Join race across workspaces (AC #5)
	res, _ = doReq("POST", "/api/v1/workspaces/"+ws1.WorkspaceID.String()+"/sessions", map[string]any{}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
	if res.StatusCode != 409 {
		t.Fatalf("expected 409 NO_READY_SOURCE, got %d", res.StatusCode)
	}

	// Simulate Index publishing one ready source in each workspace.
	_, err = db.Pool.Exec(ctx, `UPDATE source_versions SET status='ready', ready_at=now() WHERE source_id=$1 AND version=1`, upResp.SourceID)
	if err != nil {
		t.Fatalf("mark v1 ready: %v", err)
	}
	_, err = db.Pool.Exec(ctx, `UPDATE sources SET active_version=1 WHERE id=$1`, upResp.SourceID)
	if err != nil {
		t.Fatalf("set active version: %v", err)
	}
	// Also add a ready source in ws2
	ws2SrcID := uuid.New()
	_, err = db.Pool.Exec(ctx, `
		WITH s AS (INSERT INTO sources (id, workspace_id, title, target_version) VALUES ($1, $2, 'WS2 doc', 1) RETURNING id),
		v AS (INSERT INTO source_versions (workspace_id, source_id, version, input_kind, inline_text, status, ready_at, embedding_profile)
		      VALUES ($2, $1, 1, 'paste', 'ready content', 'ready', now(), 'multilingual-e5-base:768:search:v1') RETURNING version)
		UPDATE sources SET active_version = 1 WHERE id = $1
	`, ws2SrcID, ws2.WorkspaceID)
	if err != nil {
		t.Fatalf("seed ws2 ready source: %v", err)
	}

	joinKey1 := uuid.NewString()
	joinCodes := make([]int, 2)
	var winnerSessionID uuid.UUID
	var mu sync.Mutex
	wg.Add(2)
	go func() {
		defer wg.Done()
		r, e := doReq("POST", "/api/v1/workspaces/"+ws1.WorkspaceID.String()+"/sessions", map[string]any{}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": joinKey1})
		joinCodes[0] = r.StatusCode
		if r.StatusCode == 201 {
			var jr struct {
				SessionID uuid.UUID `json:"session_id"`
			}
			_ = json.Unmarshal(e.Data, &jr)
			mu.Lock()
			winnerSessionID = jr.SessionID
			mu.Unlock()
		}
	}()
	go func() {
		defer wg.Done()
		r, e := doReq("POST", "/api/v1/workspaces/"+ws2.WorkspaceID.String()+"/sessions", map[string]any{}, map[string]string{"Authorization": hdrA["Authorization"], "Idempotency-Key": uuid.NewString()})
		joinCodes[1] = r.StatusCode
		if r.StatusCode == 201 {
			var jr struct {
				SessionID uuid.UUID `json:"session_id"`
			}
			_ = json.Unmarshal(e.Data, &jr)
			mu.Lock()
			winnerSessionID = jr.SessionID
			mu.Unlock()
		}
	}()
	wg.Wait()
	if !((joinCodes[0] == 201 && joinCodes[1] == 409) || (joinCodes[0] == 409 && joinCodes[1] == 201)) {
		t.Fatalf("expected one 201 and one 409 on cross-workspace Join race, got %v", joinCodes)
	}

	// Workspace with active call cannot be deleted
	var winWS uuid.UUID
	_ = db.Pool.QueryRow(ctx, `SELECT workspace_id FROM sessions WHERE id=$1`, winnerSessionID).Scan(&winWS)
	res, _ = doReq("DELETE", "/api/v1/workspaces/"+winWS.String(), nil, hdrA)
	if res.StatusCode != 409 {
		t.Fatalf("expected 409 CALL_IN_PROGRESS on delete workspace, got %d", res.StatusCode)
	}

	// Live transcript returns 409 SESSION_NOT_FINAL
	res, _ = doReq("GET", "/api/v1/sessions/"+winnerSessionID.String()+"/transcript", nil, hdrA)
	if res.StatusCode != 409 {
		t.Fatalf("expected 409 SESSION_NOT_FINAL, got %d", res.StatusCode)
	}

	// Expire setup and run reaper -> releases slot at 0 cost
	_, err = db.Pool.Exec(ctx, `UPDATE sessions SET setup_expires_at = clock_timestamp() - interval '5 seconds' WHERE id=$1`, winnerSessionID)
	if err != nil {
		t.Fatalf("expire setup: %v", err)
	}
	reaper := service.NewSetupReaper(db.Pool, logger, time.Second)
	reaped, err := reaper.ReapOnce(ctx)
	if err != nil || reaped != 1 {
		t.Fatalf("expected 1 session reaped, got %d (err=%v)", reaped, err)
	}

	// 8. Usage & Results (AC #6, #7)
	// Simulate a settled 90-second ended call with synthesis completed & analysis retrying
	endedSess := uuid.New()
	_, err = db.Pool.Exec(ctx, `INSERT INTO sessions (id, user_id, workspace_id) VALUES ($1, $2, $3)`, endedSess, authA.UserID, ws1.WorkspaceID)
	if err != nil {
		t.Fatalf("insert ended sess: %v", err)
	}
	_, err = db.Pool.Exec(ctx, `UPDATE sessions SET status='connecting', setup_expires_at=now()+interval '90 seconds' WHERE id=$1`, endedSess)
	if err != nil {
		t.Fatalf("connecting: %v", err)
	}
	_, err = db.Pool.Exec(ctx, `UPDATE sessions SET status='active', started_at=now()-interval '90 seconds', duration_seconds=90 WHERE id=$1`, endedSess)
	if err != nil {
		t.Fatalf("active: %v", err)
	}
	_, err = db.Pool.Exec(ctx, `UPDATE sessions SET status='ended', ended_at=now(), end_reason='user_hangup', title='Cache-aside' WHERE id=$1`, endedSess)
	if err != nil {
		t.Fatalf("ended: %v", err)
	}
	_, err = db.Pool.Exec(ctx, `
		INSERT INTO usage_events (user_id, workspace_id, session_id, deduplication_key, usage_type, quantity, unit)
		VALUES ($1, $2, $3, $4, 'voice_duration', 90, 'seconds')
	`, authA.UserID, ws1.WorkspaceID, endedSess, "voice:"+endedSess.String())
	if err != nil {
		t.Fatalf("insert usage event: %v", err)
	}
	_, err = db.Pool.Exec(ctx, `
		INSERT INTO transcript_turns (session_id, sequence_no, speaker, content, start_ms, end_ms, is_final, interrupted)
		VALUES ($1, 1, 'user', 'What is cache-aside?', 0, 1200, true, false),
		       ($1, 2, 'agent', 'Read from the cache first.', 1500, 2800, true, true),
		       ($1, 3, 'agent', 'Unsettled draft.', 2800, 3000, false, false)
	`, endedSess)
	if err != nil {
		t.Fatalf("insert turn: %v", err)
	}
	_, err = db.Pool.Exec(ctx, `
		INSERT INTO post_call_jobs (session_id, task_type, status, next_attempt_at) VALUES
		($1, 'archive_transcript', 'completed', NULL),
		($1, 'conversation_synthesis', 'completed', NULL),
		($1, 'learning_analysis', 'retry_wait', now() + interval '1 minute')
	`, endedSess)
	if err != nil {
		t.Fatalf("insert post call jobs: %v", err)
	}
	_, err = db.Pool.Exec(ctx, `
		INSERT INTO session_artifacts (session_id, summary, key_points)
		VALUES ($1, 'Reviewed cache-aside.', '["TTL stale reads"]')
	`, endedSess)
	if err != nil {
		t.Fatalf("insert artifact: %v", err)
	}

	res, env = doReq("GET", "/api/v1/profile/usage", nil, hdrA)
	if res.StatusCode != 200 {
		t.Fatalf("usage summary failed: %d", res.StatusCode)
	}
	var sum struct {
		VoiceUsedSeconds int `json:"voice_used_seconds"`
		RemainingSeconds int `json:"remaining_seconds"`
	}
	_ = json.Unmarshal(env.Data, &sum)
	if sum.VoiceUsedSeconds != 90 || sum.RemainingSeconds != 1110 {
		t.Fatalf("expected used=90 remaining=1110, got %+v", sum)
	}

	res, env = doReq("GET", "/api/v1/sessions/"+endedSess.String()+"/post-call", nil, hdrA)
	var pc struct {
		Status string `json:"status"`
	}
	_ = json.Unmarshal(env.Data, &pc)
	if res.StatusCode != 200 || pc.Status != "processing" {
		t.Fatalf("expected post-call processing, got %d %+v", res.StatusCode, pc)
	}

	res, env = doReq("GET", "/api/v1/sessions/"+endedSess.String()+"/artifacts", nil, hdrA)
	var art struct {
		Status string `json:"status"`
	}
	_ = json.Unmarshal(env.Data, &art)
	if res.StatusCode != 200 || art.Status != "completed" {
		t.Fatalf("report must be readable while analysis retries, got %d %+v", res.StatusCode, art)
	}

	transcriptURL := "/api/v1/sessions/" + endedSess.String() + "/transcript?limit=1"
	var transcript struct {
		Items []struct {
			Sequence    int    `json:"sequence_no"`
			Speaker     string `json:"speaker"`
			Content     string `json:"content"`
			StartMS     int    `json:"start_ms"`
			EndMS       int    `json:"end_ms"`
			Interrupted bool   `json:"interrupted"`
		} `json:"items"`
		NextCursor *string `json:"next_cursor"`
	}
	res, env = doReq("GET", transcriptURL, nil, hdrA)
	if err := json.Unmarshal(env.Data, &transcript); err != nil {
		t.Fatal(err)
	}
	if res.StatusCode != 200 || len(transcript.Items) != 1 || transcript.Items[0].Speaker != "user" ||
		transcript.Items[0].Sequence != 1 || transcript.NextCursor == nil || *transcript.NextCursor == "" {
		t.Fatalf("expected the learner turn and a cursor, got %d %+v", res.StatusCode, transcript)
	}
	res, env = doReq("GET", transcriptURL+"&cursor="+*transcript.NextCursor, nil, hdrA)
	transcript.Items = nil
	if err := json.Unmarshal(env.Data, &transcript); err != nil {
		t.Fatal(err)
	}
	if res.StatusCode != 200 || len(transcript.Items) != 1 || transcript.NextCursor != nil {
		t.Fatalf("expected just the settled agent turn, got %d %+v", res.StatusCode, transcript)
	}
	reply := transcript.Items[0]
	if reply.Sequence != 2 || reply.Speaker != "agent" || reply.Content != "Read from the cache first." ||
		reply.StartMS != 1500 || reply.EndMS != 2800 || !reply.Interrupted {
		t.Fatalf("unexpected agent turn: %+v", reply)
	}

	t.Run("archived transcript pagination", func(t *testing.T) {
		// Simulate pruning only this fixture's turns after the DB-backed assertions.
		key := "transcripts/" + endedSess.String() + "/v1/test.json"
		turns := make([]map[string]any, 250)
		for i := range turns {
			turns[i] = map[string]any{"sequence_no": i + 1, "speaker": "user", "content": fmt.Sprintf("turn %d", i+1), "citations": []any{}}
		}
		body, err := json.Marshal(map[string]any{"session_id": endedSess, "format_version": 1, "turns": turns})
		if err != nil {
			t.Fatal(err)
		}
		if _, err = storage.PutObject(ctx, key, "application/json", utils.SHA256Base64(body), body); err != nil {
			t.Fatal(err)
		}
		defer func() {
			if err := storage.DeleteObject(ctx, key); err != nil {
				t.Error(err)
			}
			if _, err := db.Pool.Exec(ctx, `DELETE FROM transcripts WHERE session_id=$1`, endedSess); err != nil {
				t.Error(err)
			}
		}()
		if _, err = db.Pool.Exec(ctx, `INSERT INTO transcripts(session_id,object_key,size_bytes,checksum,turn_count) VALUES ($1,$2,$3,$4,$5)`, endedSess, key, len(body), utils.SHA256Hex(body), len(turns)); err != nil {
			t.Fatal(err)
		}
		if _, err = db.Pool.Exec(ctx, `DELETE FROM transcript_turns WHERE session_id=$1`, endedSess); err != nil {
			t.Fatal(err)
		}
		path := "/api/v1/sessions/" + endedSess.String() + "/transcript?limit=100"
		next := path
		seen := 0
		for page, want := range []int{100, 100, 50} {
			res, env := doReq("GET", next, nil, hdrA)
			var data struct {
				Items []struct {
					Sequence int    `json:"sequence_no"`
					Content  string `json:"content"`
				} `json:"items"`
				Next *string `json:"next_cursor"`
			}
			if res.StatusCode != 200 || json.Unmarshal(env.Data, &data) != nil || len(data.Items) != want {
				t.Fatalf("page %d: status %d, got %d turns, want %d", page+1, res.StatusCode, len(data.Items), want)
			}
			for _, turn := range data.Items {
				seen++
				if turn.Sequence != seen || turn.Content != fmt.Sprintf("turn %d", seen) {
					t.Fatalf("expected turn %d, got sequence %d", seen, turn.Sequence)
				}
			}
			if seen < len(turns) {
				if data.Next == nil || *data.Next == "" {
					t.Fatal("missing archive cursor")
				}
				next = path + "&cursor=" + *data.Next
			} else if data.Next != nil {
				t.Fatal("unexpected final cursor")
			}
		}
		check := func(url string, headers map[string]string, want int) {
			t.Helper()
			r, _ := doReq("GET", url, nil, headers)
			if r.StatusCode != want {
				t.Fatalf("got %d, want %d", r.StatusCode, want)
			}
		}
		check(path+"&cursor=invalid", hdrA, 400)
		check(path, hdrB, 404)
		if _, err = db.Pool.Exec(ctx, `UPDATE transcripts SET checksum=$2 WHERE session_id=$1`, endedSess, strings.Repeat("0", 64)); err != nil {
			t.Fatal(err)
		}
		check(path, hdrA, 503)
		if _, err = db.Pool.Exec(ctx, `UPDATE transcripts SET checksum=$2 WHERE session_id=$1`, endedSess, utils.SHA256Hex(body)); err != nil {
			t.Fatal(err)
		}
		if err = storage.DeleteObject(ctx, key); err != nil {
			t.Fatal(err)
		}
		check(path, hdrA, 503)
		emptyBody := []byte(`{"format_version":1,"turns":[]}`)
		if _, err = storage.PutObject(ctx, key, "application/json", utils.SHA256Base64(emptyBody), emptyBody); err != nil {
			t.Fatal(err)
		}
		if _, err = db.Pool.Exec(ctx, `UPDATE transcripts SET checksum=$2,turn_count=0,size_bytes=$3 WHERE session_id=$1`, endedSess, utils.SHA256Hex(emptyBody), len(emptyBody)); err != nil {
			t.Fatal(err)
		}
		r, empty := doReq("GET", path, nil, hdrA)
		var result struct {
			Items []json.RawMessage `json:"items"`
			Next  *string           `json:"next_cursor"`
		}
		if r.StatusCode != 200 || json.Unmarshal(empty.Data, &result) != nil || result.Items == nil || len(result.Items) != 0 || result.Next != nil {
			t.Fatal("expected empty transcript")
		}
	})
	// Cross-account 404 on transcript, artifact, and usage event filter
	res, _ = doReq("GET", "/api/v1/sessions/"+endedSess.String()+"/transcript", nil, hdrB)
	if res.StatusCode != 404 {
		t.Fatalf("expected 404 for foreign transcript, got %d", res.StatusCode)
	}
	res, _ = doReq("GET", "/api/v1/sessions/"+endedSess.String()+"/artifacts", nil, hdrB)
	if res.StatusCode != 404 {
		t.Fatalf("expected 404 for foreign artifact, got %d", res.StatusCode)
	}
	res, _ = doReq("GET", "/api/v1/profile/usage/events?session_id="+endedSess.String(), nil, hdrB)
	if res.StatusCode != 404 {
		t.Fatalf("expected 404 for foreign usage filter, got %d", res.StatusCode)
	}
}
