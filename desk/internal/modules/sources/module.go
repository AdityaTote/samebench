package sources

import (
	"time"

	"desk/internal/lib/s3"

	"github.com/jackc/pgx/v5/pgxpool"
)

type Module struct {
	Service *Service
	Handler *Handler
}

type Params struct {
	Pool             *pgxpool.Pool
	Storage          *s3.Client
	CursorSecret     []byte
	SourceMaxBytes   int64
	UploadURLTTL     time.Duration
	PasteMaxChars    int
	PasteInlineBytes int
	AllowedMIMEs     map[string]struct{}
	EmbeddingProfile string
	WorkExchange     string
	IngestRoutingKey string
}

func NewModule(p Params) *Module {
	svc := NewService(ServiceParams(p))
	return &Module{Service: svc, Handler: NewHandler(svc)}
}
