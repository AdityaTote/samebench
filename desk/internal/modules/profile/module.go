package profile

import (
	"time"

	"desk/internal/lib/s3"
	"desk/internal/lib/tokens"

	"github.com/jackc/pgx/v5/pgxpool"
)

type Module struct {
	Service *Service
	Handler *Handler
}

type Params struct {
	Pool             *pgxpool.Pool
	Storage          *s3.Client
	Tokens           *tokens.Manager
	AvatarMaxBytes   int64
	UploadURLTTL     time.Duration
	AvatarReadURLTTL time.Duration
}

func NewModule(p Params) *Module {
	svc := NewService(ServiceParams{
		Pool:             p.Pool,
		Storage:          p.Storage,
		Tokens:           p.Tokens,
		AvatarMaxBytes:   p.AvatarMaxBytes,
		UploadURLTTL:     p.UploadURLTTL,
		AvatarReadURLTTL: p.AvatarReadURLTTL,
	})
	return &Module{Service: svc, Handler: NewHandler(svc)}
}
