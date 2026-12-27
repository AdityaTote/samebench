package server

import (
	"log/slog"
	"net/http"
	"time"

	"desk/internal/config"
	"desk/internal/lib/oauth"
	"desk/internal/lib/rabbitmq"
	"desk/internal/lib/s3"
	"desk/internal/lib/tokens"
	"desk/internal/middleware"
	"desk/internal/modules/auth"
	"desk/internal/modules/health"
	"desk/internal/modules/profile"
	"desk/internal/modules/results"
	"desk/internal/modules/sessions"
	"desk/internal/modules/sources"
	"desk/internal/modules/usage"
	"desk/internal/modules/workspaces"
	"desk/internal/utils"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

type Dependencies struct {
	Config   *config.Config
	Pool     *pgxpool.Pool
	Storage  *s3.Client
	Broker   *rabbitmq.Client
	Google   *oauth.GoogleClient
	Tokens   *tokens.Manager
	Logger   *slog.Logger
	DBPinger health.Pinger
}

func NewRouter(d Dependencies) chi.Router {
	r := chi.NewRouter()
	r.Use(middleware.RequestID(d.Config.TrustedProxyHeaders))
	r.Use(middleware.Logger(d.Logger))
	r.Use(middleware.Recoverer(d.Logger))
	r.Use(middleware.CORS(d.Config.AllowedOriginsList))

	r.NotFound(func(w http.ResponseWriter, r *http.Request) {
		utils.Error(w, http.StatusNotFound, "NOT_FOUND", "Route not found.")
	})
	r.MethodNotAllowed(func(w http.ResponseWriter, r *http.Request) {
		utils.Error(w, http.StatusMethodNotAllowed, "METHOD_NOT_ALLOWED", "Method not allowed for this route.")
	})

	healthHandler := health.NewHandler(d.DBPinger, d.Broker)
	health.RegisterRoutes(r, healthHandler)

	authMod := auth.NewModule(auth.Params{
		Pool:              d.Pool,
		Tokens:            d.Tokens,
		Google:            d.Google,
		CookieSecure:      d.Config.CookieSecure,
		RefreshCookieName: d.Config.RefreshCookieName(),
		OAuthCookieName:   d.Config.OAuthCookieName(),
		RefreshTTL:        d.Config.AuthRefreshTTL(),
		OAuthTxTTL:        d.Config.OAuthTxTTL(),
		AllowedOrigins:    d.Config.AllowedOriginsList,
	})
	authMW := middleware.Authenticate(d.Tokens, authMod.Service)
	auth.RegisterRoutes(r, authMod.Handler, authMW)

	profileMod := profile.NewModule(profile.Params{
		Pool:             d.Pool,
		Storage:          d.Storage,
		Tokens:           d.Tokens,
		AvatarMaxBytes:   d.Config.AvatarMaxBytes,
		UploadURLTTL:     d.Config.UploadURLTTL(),
		AvatarReadURLTTL: d.Config.AvatarReadURLTTL(),
	})
	profile.RegisterRoutes(r, profileMod.Handler, authMW)

	wsMod := workspaces.NewModule(d.Pool, d.Config.CursorSecret)
	workspaces.RegisterRoutes(r, wsMod.Handler, authMW)

	sourcesMod := sources.NewModule(sources.Params{
		Pool:             d.Pool,
		Storage:          d.Storage,
		CursorSecret:     d.Config.CursorSecret,
		SourceMaxBytes:   d.Config.SourceMaxBytes,
		UploadURLTTL:     d.Config.UploadURLTTL(),
		PasteMaxChars:    d.Config.PasteMaxChars,
		PasteInlineBytes: d.Config.PasteInlineMaxBytes,
		AllowedMIMEs:     d.Config.AllowedSourceMIMEMap,
		EmbeddingProfile: d.Config.EmbeddingProfile,
		WorkExchange:     d.Config.RabbitMQWorkExchange,
		IngestRoutingKey: d.Config.RabbitMQIngestRouteKey,
	})
	sources.RegisterRoutes(r, sourcesMod.Handler, authMW)

	sessionsMod := sessions.NewModule(sessions.Params{
		Pool:              d.Pool,
		Tokens:            d.Tokens,
		CursorSecret:      d.Config.CursorSecret,
		TutorSignalingURL: d.Config.TutorSignalingURL,
		SetupTimeout:      d.Config.SessionSetupTimeout(),
		GrantTTL:          d.Config.SessionGrantTTL(),
	})
	sessions.RegisterRoutes(r, sessionsMod.Handler, authMW)

	resultsMod := results.NewModule(d.Pool, d.Storage, d.Config.CursorSecret)
	results.RegisterRoutes(r, resultsMod.Handler, authMW)

	usageMod := usage.NewModule(d.Pool, d.Config.CursorSecret)
	usage.RegisterRoutes(r, usageMod.Handler, authMW)

	return r
}

func NewHTTPServer(addr string, handler http.Handler) *http.Server {
	return &http.Server{
		Addr:              addr,
		Handler:           handler,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
}
