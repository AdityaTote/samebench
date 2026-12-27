package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"

	"desk/internal/config"
	"desk/internal/database"
	"desk/internal/lib/oauth"
	"desk/internal/lib/rabbitmq"
	"desk/internal/lib/s3"
	"desk/internal/lib/tokens"
	"desk/internal/observability"
	"desk/internal/server"
	"desk/internal/service"
)

func main() {
	logger := observability.NewLogger(os.Getenv("APP_ENV"), os.Getenv("LOG_LEVEL"))
	if err := run(logger); err != nil {
		logger.Error("desk_fatal", "error", err.Error())
		os.Exit(1)
	}
}

func run(logger *slog.Logger) error {
	cfg, err := config.Load()
	if err != nil {
		return fmt.Errorf("load config: %w", err)
	}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	db, err := database.New(ctx, database.Params{
		Host:        cfg.DatabaseHost,
		Port:        cfg.DatabasePort,
		Name:        cfg.DatabaseName,
		User:        cfg.DatabaseUser,
		Password:    cfg.DatabasePassword,
		SSLMode:     cfg.DatabaseSSLMode,
		PingTimeout: cfg.DatabasePingTimeoutDuration(),
	})
	if err != nil {
		return fmt.Errorf("connect database: %w", err)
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
		return fmt.Errorf("init s3 client: %w", err)
	}

	// Lazy connection lets Desk boot and report 503 on /api/ready during temporary broker outages.
	broker := rabbitmq.NewLazy(rabbitmq.Config{
		URI:            cfg.RabbitMQURI,
		WorkExchange:   cfg.RabbitMQWorkExchange,
		EventsExchange: cfg.RabbitMQEventsExchange,
		IngestQueue:    cfg.RabbitMQIngestQueue,
		IngestRouteKey: cfg.RabbitMQIngestRouteKey,
	})
	defer func() { _ = broker.Close() }()

	googleClient := oauth.NewGoogleClient(oauth.GoogleParams{
		ClientID:        cfg.GoogleClientID,
		ClientSecret:    cfg.GoogleClientSecret,
		RedirectURI:     cfg.GoogleRedirectURI,
		LinkRedirectURI: cfg.GoogleLinkRedirectURI,
		Scopes:          cfg.GoogleScopesList,
	})

	tokenMgr := tokens.NewManager(tokens.Params{
		AccessSecret:  cfg.AccessTokenSecret,
		AvatarSecret:  cfg.AvatarReceiptSecret,
		VoicePrivKey:  cfg.VoicePrivateKey,
		VoicePubKey:   cfg.VoicePublicKey,
		Issuer:        cfg.VoiceSigningIssuer,
		VoiceAudience: cfg.VoiceSigningAudience,
		AccessTTL:     cfg.AuthAccessTTL(),
	})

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

	addr := fmt.Sprintf("%s:%s", cfg.Host, cfg.Port)
	httpServer := server.NewHTTPServer(addr, router)

	// Start bounded background workers (outbox relay & abandoned setup reaper).
	bgCtx, bgCancel := context.WithCancel(context.Background())
	var wg sync.WaitGroup

	relay := service.NewOutboxRelay(service.OutboxParams{
		Pool:          db.Pool,
		Publisher:     broker,
		Logger:        logger,
		PollInterval:  cfg.OutboxPollInterval(),
		BatchSize:     cfg.OutboxBatchSize,
		LeaseDuration: cfg.OutboxLeaseDuration(),
		WorkExchange:  cfg.RabbitMQWorkExchange,
	})
	wg.Add(1)
	go func() {
		defer wg.Done()
		relay.Run(bgCtx)
	}()

	reaper := service.NewSetupReaper(db.Pool, logger, cfg.SessionReaperInterval())
	wg.Add(1)
	go func() {
		defer wg.Done()
		reaper.Run(bgCtx)
	}()

	errCh := make(chan error, 1)
	go func() {
		logger.Info("desk_starting", "addr", addr, "env", cfg.AppEnv)
		if err := httpServer.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			errCh <- err
		}
		close(errCh)
	}()

	select {
	case err := <-errCh:
		bgCancel()
		wg.Wait()
		return err
	case <-ctx.Done():
		logger.Info("desk_shutting_down")
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		_ = httpServer.Shutdown(shutdownCtx)
		bgCancel()
		wg.Wait()
		logger.Info("desk_stopped")
		return nil
	}
}
