package auth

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
	Google            OAuthProvider
	CookieSecure      bool
	RefreshCookieName string
	OAuthCookieName   string
	RefreshTTL        time.Duration
	OAuthTxTTL        time.Duration
	AllowedOrigins    []string
}

func NewModule(p Params) *Module {
	svc := NewService(ServiceParams{
		Pool:       p.Pool,
		Tokens:     p.Tokens,
		Google:     p.Google,
		RefreshTTL: p.RefreshTTL,
		OAuthTxTTL: p.OAuthTxTTL,
	})
	handler := NewHandler(HandlerParams{
		Service:           svc,
		CookieSecure:      p.CookieSecure,
		RefreshCookieName: p.RefreshCookieName,
		OAuthCookieName:   p.OAuthCookieName,
		RefreshTTL:        p.RefreshTTL,
		OAuthTxTTL:        p.OAuthTxTTL,
		AllowedOrigins:    p.AllowedOrigins,
	})
	return &Module{Service: svc, Handler: handler}
}
