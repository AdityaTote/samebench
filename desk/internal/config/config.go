package config

import (
	"crypto/ed25519"
	"crypto/rand"
	"crypto/x509"
	"encoding/base64"
	"encoding/pem"
	"fmt"
	"os"
	"strings"
	"time"

	"github.com/knadh/koanf/parsers/dotenv"
	"github.com/knadh/koanf/providers/env"
	"github.com/knadh/koanf/providers/file"
	"github.com/knadh/koanf/v2"
)

type Config struct {
	Port                string `koanf:"PORT"`
	Host                string `koanf:"HOST"`
	AppEnv              string `koanf:"APP_ENV"`
	CorsAllowedOrigins  string `koanf:"CORS_ALLOWED_ORIGINS"`
	CookieSecure        bool   `koanf:"COOKIE_SECURE"`
	TrustedProxyHeaders bool   `koanf:"TRUSTED_PROXY_HEADERS"`

	DatabaseHost        string `koanf:"DATABASE_HOST"`
	DatabasePort        string `koanf:"DATABASE_PORT"`
	DatabaseName        string `koanf:"DATABASE_NAME"`
	DatabaseUser        string `koanf:"DATABASE_USER"`
	DatabasePassword    string `koanf:"DATABASE_PASSWORD"`
	DatabaseSSLMode     string `koanf:"DATABASE_SSL_MODE"`
	DatabasePingTimeout int    `koanf:"DATABASE_PING_TIMEOUT_SECONDS"`

	RabbitMQURI            string `koanf:"RABBITMQ_URI"`
	RabbitMQWorkExchange   string `koanf:"RABBITMQ_WORK_EXCHANGE"`
	RabbitMQEventsExchange string `koanf:"RABBITMQ_EVENTS_EXCHANGE"`
	RabbitMQIngestQueue    string `koanf:"RABBITMQ_INGEST_QUEUE"`
	RabbitMQIngestRouteKey string `koanf:"RABBITMQ_INGEST_ROUTING_KEY"`
	OutboxPollIntervalMS   int    `koanf:"OUTBOX_POLL_INTERVAL_MS"`
	OutboxBatchSize        int    `koanf:"OUTBOX_BATCH_SIZE"`
	OutboxLeaseSeconds     int    `koanf:"OUTBOX_LEASE_SECONDS"`

	AwsAccessKey    string `koanf:"AWS_ACCESS_KEY"`
	AwsSecretKey    string `koanf:"AWS_SECRET_KEY"`
	AwsRegion       string `koanf:"AWS_REGION"`
	AwsBucketName   string `koanf:"AWS_S3_BUCKET_NAME"`
	AwsS3Endpoint   string `koanf:"AWS_S3_ENDPOINT"`
	AwsUsePathStyle bool   `koanf:"AWS_S3_USE_PATH_STYLE"`

	SourceMaxBytes         int64  `koanf:"SOURCE_MAX_BYTES"`
	AvatarMaxBytes         int64  `koanf:"AVATAR_MAX_BYTES"`
	UploadURLTTLSeconds    int    `koanf:"UPLOAD_URL_TTL_SECONDS"`
	AvatarReadURLTTLSecs   int    `koanf:"AVATAR_READ_URL_TTL_SECONDS"`
	PasteMaxChars          int    `koanf:"PASTE_MAX_CHARS"`
	PasteInlineMaxBytes    int    `koanf:"PASTE_INLINE_MAX_BYTES"`
	AllowedSourceMIMETypes string `koanf:"ALLOWED_SOURCE_MIME_TYPES"`
	EmbeddingProfile       string `koanf:"EMBEDDING_PROFILE"`

	GoogleClientID        string `koanf:"GOOGLE_CLIENT_ID"`
	GoogleClientSecret    string `koanf:"GOOGLE_CLIENT_SECRET"`
	GoogleRedirectURI     string `koanf:"GOOGLE_REDIRECT_URI"`
	GoogleLinkRedirectURI string `koanf:"GOOGLE_LINK_REDIRECT_URI"`
	GoogleScopes          string `koanf:"GOOGLE_SCOPES"`

	AccessTokenSecret          string `koanf:"ACCESS_TOKEN_SECRET"`
	AvatarReceiptSecret        string `koanf:"AVATAR_RECEIPT_SECRET"`
	VoiceTokenPrivateKeyB64    string `koanf:"VOICE_TOKEN_PRIVATE_KEY_B64"`
	VoiceSigningIssuer         string `koanf:"VOICE_SIGNING_ISSUER"`
	VoiceSigningAudience       string `koanf:"VOICE_SIGNING_AUDIENCE"`
	TutorSignalingURL          string `koanf:"TUTOR_SIGNALING_URL"`
	SessionSetupTimeoutSeconds int    `koanf:"SESSION_SETUP_TIMEOUT_SECONDS"`
	SessionGrantTTLSeconds     int    `koanf:"SESSION_GRANT_TTL_SECONDS"`
	SessionReaperIntervalSecs  int    `koanf:"SESSION_REAPER_INTERVAL_SECONDS"`
	AuthAccessTTLSeconds       int    `koanf:"AUTH_ACCESS_TTL_SECONDS"`
	AuthRefreshTTLSeconds      int    `koanf:"AUTH_REFRESH_TTL_SECONDS"`
	OAuthTxTTLSeconds          int    `koanf:"OAUTH_TX_TTL_SECONDS"`

	// Derived typed settings
	AllowedOriginsList   []string
	AllowedSourceMIMEMap map[string]struct{}
	GoogleScopesList     []string
	VoicePrivateKey      ed25519.PrivateKey
	VoicePublicKey       ed25519.PublicKey
	CursorSecret         []byte
}

func (c *Config) RefreshCookieName() string {
	if c.CookieSecure {
		return "__Host-sb_refresh"
	}
	return "sb_refresh"
}

func (c *Config) OAuthCookieName() string {
	if c.CookieSecure {
		return "__Host-sb_oauth"
	}
	return "sb_oauth"
}

func (c *Config) UploadURLTTL() time.Duration {
	return time.Duration(c.UploadURLTTLSeconds) * time.Second
}

func (c *Config) AvatarReadURLTTL() time.Duration {
	return time.Duration(c.AvatarReadURLTTLSecs) * time.Second
}

func (c *Config) AuthAccessTTL() time.Duration {
	return time.Duration(c.AuthAccessTTLSeconds) * time.Second
}

func (c *Config) AuthRefreshTTL() time.Duration {
	return time.Duration(c.AuthRefreshTTLSeconds) * time.Second
}

func (c *Config) OAuthTxTTL() time.Duration {
	return time.Duration(c.OAuthTxTTLSeconds) * time.Second
}

func (c *Config) SessionSetupTimeout() time.Duration {
	return time.Duration(c.SessionSetupTimeoutSeconds) * time.Second
}

func (c *Config) SessionGrantTTL() time.Duration {
	return time.Duration(c.SessionGrantTTLSeconds) * time.Second
}

func (c *Config) OutboxPollInterval() time.Duration {
	return time.Duration(c.OutboxPollIntervalMS) * time.Millisecond
}

func (c *Config) OutboxLeaseDuration() time.Duration {
	return time.Duration(c.OutboxLeaseSeconds) * time.Second
}

func (c *Config) SessionReaperInterval() time.Duration {
	return time.Duration(c.SessionReaperIntervalSecs) * time.Second
}

func (c *Config) DatabasePingTimeoutDuration() time.Duration {
	return time.Duration(c.DatabasePingTimeout) * time.Second
}

func (c *Config) GoogleEnabled() bool {
	return c.GoogleClientID != "" && c.GoogleClientSecret != "" && c.GoogleRedirectURI != ""
}

const defaultAllowedMIMETypes = "application/pdf,application/msword,application/vnd.ms-powerpoint,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.presentationml.presentation,text/plain,text/markdown,text/vtt,application/x-subrip,application/srt,image/png,image/jpeg,image/webp,audio/mpeg,audio/wav,audio/mp4,audio/x-m4a,video/mp4,video/webm"

func Load() (*Config, error) {
	k := koanf.New(".")

	if _, err := os.Stat(".env"); err == nil {
		if err := k.Load(file.Provider(".env"), dotenv.Parser()); err != nil {
			return nil, fmt.Errorf("load .env: %w", err)
		}
	}

	if err := k.Load(env.Provider("", ".", nil), nil); err != nil {
		return nil, fmt.Errorf("load env: %w", err)
	}

	cfg := Config{
		Port:                       "8080",
		Host:                       "127.0.0.1",
		AppEnv:                     "development",
		CookieSecure:               true,
		DatabaseSSLMode:            "disable",
		DatabasePingTimeout:        5,
		RabbitMQWorkExchange:       "samebench.work",
		RabbitMQEventsExchange:     "samebench.events",
		RabbitMQIngestQueue:        "ingest.work.v1",
		RabbitMQIngestRouteKey:     "source.ingestion.v1",
		OutboxPollIntervalMS:       1000,
		OutboxBatchSize:            20,
		OutboxLeaseSeconds:         30,
		AwsRegion:                  "us-east-1",
		SourceMaxBytes:             52428800,
		AvatarMaxBytes:             5242880,
		UploadURLTTLSeconds:        600,
		AvatarReadURLTTLSecs:       300,
		PasteMaxChars:              100000,
		PasteInlineMaxBytes:        8192,
		AllowedSourceMIMETypes:     defaultAllowedMIMETypes,
		EmbeddingProfile:           "multilingual-e5-base:768:search:v1",
		GoogleScopes:               "openid email profile",
		VoiceSigningIssuer:         "samebench-desk",
		VoiceSigningAudience:       "samebench-tutor",
		SessionSetupTimeoutSeconds: 90,
		SessionGrantTTLSeconds:     60,
		SessionReaperIntervalSecs:  15,
		AuthAccessTTLSeconds:       86400,
		AuthRefreshTTLSeconds:      2592000,
		OAuthTxTTLSeconds:          600,
	}

	if err := k.Unmarshal("", &cfg); err != nil {
		return nil, fmt.Errorf("unmarshal config: %w", err)
	}

	if err := cfg.validateAndDerive(); err != nil {
		return nil, err
	}
	return &cfg, nil
}

func (c *Config) validateAndDerive() error {
	required := []struct {
		name string
		val  string
	}{
		{"DATABASE_HOST", c.DatabaseHost},
		{"DATABASE_PORT", c.DatabasePort},
		{"DATABASE_NAME", c.DatabaseName},
		{"DATABASE_USER", c.DatabaseUser},
		{"DATABASE_PASSWORD", c.DatabasePassword},
		{"RABBITMQ_URI", c.RabbitMQURI},
		{"AWS_REGION", c.AwsRegion},
		{"AWS_S3_BUCKET_NAME", c.AwsBucketName},
		{"ACCESS_TOKEN_SECRET", c.AccessTokenSecret},
		{"AVATAR_RECEIPT_SECRET", c.AvatarReceiptSecret},
		{"TUTOR_SIGNALING_URL", c.TutorSignalingURL},
	}
	for _, r := range required {
		if strings.TrimSpace(r.val) == "" {
			return fmt.Errorf("missing required setting: %s", r.name)
		}
	}
	if len(c.AccessTokenSecret) < 32 {
		return fmt.Errorf("invalid setting: ACCESS_TOKEN_SECRET must be at least 32 bytes")
	}
	if len(c.AvatarReceiptSecret) < 32 {
		return fmt.Errorf("invalid setting: AVATAR_RECEIPT_SECRET must be at least 32 bytes")
	}
	if c.AppEnv == "production" && !c.CookieSecure {
		return fmt.Errorf("invalid setting: COOKIE_SECURE must be true in production")
	}
	if c.SourceMaxBytes <= 0 || c.AvatarMaxBytes <= 0 {
		return fmt.Errorf("invalid setting: upload byte limits must be positive")
	}
	if c.PasteInlineMaxBytes <= 0 || c.PasteInlineMaxBytes > 8192 {
		return fmt.Errorf("invalid setting: PASTE_INLINE_MAX_BYTES must be between 1 and 8192")
	}
	if c.PasteMaxChars <= 0 {
		return fmt.Errorf("invalid setting: PASTE_MAX_CHARS must be positive")
	}
	if c.SessionGrantTTLSeconds <= 0 || c.SessionGrantTTLSeconds > 60 {
		return fmt.Errorf("invalid setting: SESSION_GRANT_TTL_SECONDS must be between 1 and 60")
	}
	if c.OutboxBatchSize <= 0 || c.OutboxLeaseSeconds <= 0 || c.OutboxPollIntervalMS <= 0 {
		return fmt.Errorf("invalid setting: outbox settings must be positive")
	}

	c.AllowedOriginsList = splitCSV(c.CorsAllowedOrigins)
	c.AllowedSourceMIMEMap = make(map[string]struct{})
	for _, m := range splitCSV(c.AllowedSourceMIMETypes) {
		c.AllowedSourceMIMEMap[strings.ToLower(m)] = struct{}{}
	}
	if len(c.AllowedSourceMIMEMap) == 0 {
		return fmt.Errorf("invalid setting: ALLOWED_SOURCE_MIME_TYPES cannot be empty")
	}
	c.GoogleScopesList = strings.Fields(c.GoogleScopes)
	if len(c.GoogleScopesList) == 0 {
		c.GoogleScopesList = []string{"openid", "email", "profile"}
	}
	if c.GoogleLinkRedirectURI == "" {
		c.GoogleLinkRedirectURI = c.GoogleRedirectURI
	}

	priv, pub, err := parseOrGenerateVoiceKey(c.VoiceTokenPrivateKeyB64, c.AppEnv)
	if err != nil {
		return fmt.Errorf("invalid setting VOICE_TOKEN_PRIVATE_KEY_B64: %w", err)
	}
	c.VoicePrivateKey = priv
	c.VoicePublicKey = pub
	c.CursorSecret = []byte(c.AccessTokenSecret)
	return nil
}

func parseOrGenerateVoiceKey(raw, appEnv string) (ed25519.PrivateKey, ed25519.PublicKey, error) {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		if appEnv == "production" {
			return nil, nil, fmt.Errorf("required in production")
		}
		pub, priv, err := ed25519.GenerateKey(rand.Reader)
		return priv, pub, err
	}
	decoded, err := base64.StdEncoding.DecodeString(raw)
	if err != nil {
		return nil, nil, fmt.Errorf("base64 decode: %w", err)
	}
	if len(decoded) == ed25519.SeedSize {
		priv := ed25519.NewKeyFromSeed(decoded)
		return priv, priv.Public().(ed25519.PublicKey), nil
	}
	if len(decoded) == ed25519.PrivateKeySize {
		priv := ed25519.PrivateKey(decoded)
		return priv, priv.Public().(ed25519.PublicKey), nil
	}
	if block, _ := pem.Decode(decoded); block != nil {
		key, err := x509.ParsePKCS8PrivateKey(block.Bytes)
		if err != nil {
			return nil, nil, fmt.Errorf("parse pkcs8: %w", err)
		}
		edPriv, ok := key.(ed25519.PrivateKey)
		if !ok {
			return nil, nil, fmt.Errorf("key is not ed25519")
		}
		return edPriv, edPriv.Public().(ed25519.PublicKey), nil
	}
	key, err := x509.ParsePKCS8PrivateKey(decoded)
	if err == nil {
		if edPriv, ok := key.(ed25519.PrivateKey); ok {
			return edPriv, edPriv.Public().(ed25519.PublicKey), nil
		}
	}
	return nil, nil, fmt.Errorf("expected 32-byte seed, 64-byte private key, or PKCS8 PEM")
}

func splitCSV(s string) []string {
	var out []string
	for _, part := range strings.Split(s, ",") {
		if t := strings.TrimSpace(part); t != "" {
			out = append(out, t)
		}
	}
	return out
}
