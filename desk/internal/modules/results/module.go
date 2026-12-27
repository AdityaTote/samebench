package results

import (
	"desk/internal/lib/s3"

	"github.com/jackc/pgx/v5/pgxpool"
)

type Module struct {
	Service *Service
	Handler *Handler
}

func NewModule(pool *pgxpool.Pool, storage *s3.Client, cursorSecret []byte) *Module {
	svc := NewService(pool, storage, cursorSecret)
	return &Module{Service: svc, Handler: NewHandler(svc)}
}
