package workspaces

import "github.com/jackc/pgx/v5/pgxpool"

type Module struct {
	Service *Service
	Handler *Handler
}

func NewModule(pool *pgxpool.Pool, cursorSecret []byte) *Module {
	svc := NewService(pool, cursorSecret)
	return &Module{Service: svc, Handler: NewHandler(svc)}
}
