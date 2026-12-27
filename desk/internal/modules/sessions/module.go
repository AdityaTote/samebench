package sessions

import (
	"time"

	"desk/internal/lib/tokens"

	"github.com/jackc/pgx/v5/pgxpool"
)

type Module struct {
	Service *Service
	Handler *Handler
}

type Params struct {
	Pool              *pgxpool.Pool
	Tokens            *tokens.Manager
	CursorSecret      []byte
	TutorSignalingURL string
	SetupTimeout      time.Duration
	GrantTTL          time.Duration
}

func NewModule(p Params) *Module {
	svc := NewService(ServiceParams(p))
	return &Module{Service: svc, Handler: NewHandler(svc)}
}
