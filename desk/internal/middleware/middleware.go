package middleware

import (
	"context"
	"log/slog"
	"net/http"
	"runtime/debug"
	"slices"
	"strings"
	"time"

	"desk/internal/lib/tokens"
	"desk/internal/utils"

	"github.com/go-chi/chi/v5"
	"github.com/google/uuid"
)

type ctxKey string

const (
	requestIDKey ctxKey = "request_id"
	principalKey ctxKey = "principal"
)

type Principal struct {
	UserID    uuid.UUID
	SessionID uuid.UUID
}

func RequestIDFromContext(ctx context.Context) uuid.UUID {
	if id, ok := ctx.Value(requestIDKey).(uuid.UUID); ok {
		return id
	}
	return uuid.Nil
}

func PrincipalFromContext(ctx context.Context) (Principal, bool) {
	p, ok := ctx.Value(principalKey).(Principal)
	return p, ok
}

func WithPrincipal(ctx context.Context, p Principal) context.Context {
	return context.WithValue(ctx, principalKey, p)
}

func RequestID(trustProxy bool) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			var id uuid.UUID
			if trustProxy {
				if raw := strings.TrimSpace(r.Header.Get("X-Request-ID")); len(raw) <= 64 {
					if parsed, err := uuid.Parse(raw); err == nil {
						id = parsed
					}
				}
			}
			if id == uuid.Nil {
				id = uuid.New()
			}
			w.Header().Set("X-Request-ID", id.String())
			ctx := context.WithValue(r.Context(), requestIDKey, id)
			next.ServeHTTP(w, r.WithContext(ctx))
		})
	}
}

type statusWriter struct {
	http.ResponseWriter
	status int
}

func (sw *statusWriter) WriteHeader(code int) {
	sw.status = code
	sw.ResponseWriter.WriteHeader(code)
}

func Logger(logger *slog.Logger) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			start := time.Now()
			sw := &statusWriter{ResponseWriter: w, status: http.StatusOK}
			next.ServeHTTP(sw, r)
			route := ""
			if rctx := chi.RouteContext(r.Context()); rctx != nil {
				route = rctx.RoutePattern()
			}
			logger.Info("http_request",
				"service", "desk",
				"request_id", RequestIDFromContext(r.Context()).String(),
				"method", r.Method,
				"route", route,
				"status", sw.status,
				"elapsed_ms", time.Since(start).Milliseconds(),
			)
		})
	}
}

func Recoverer(logger *slog.Logger) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			defer func() {
				if rec := recover(); rec != nil {
					logger.Error("http_panic",
						"service", "desk",
						"request_id", RequestIDFromContext(r.Context()).String(),
						"panic", rec,
						"stack", string(debug.Stack()),
					)
					utils.Error(w, http.StatusInternalServerError, "INTERNAL_ERROR", "An unexpected error occurred.")
				}
			}()
			next.ServeHTTP(w, r)
		})
	}
}

func NoStore(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		next.ServeHTTP(w, r)
	})
}

func CORS(allowedOrigins []string) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			origin := r.Header.Get("Origin")
			if origin != "" && slices.Contains(allowedOrigins, origin) {
				w.Header().Set("Access-Control-Allow-Origin", origin)
				w.Header().Set("Access-Control-Allow-Credentials", "true")
				w.Header().Set("Vary", "Origin")
				w.Header().Set("Access-Control-Allow-Headers", "Authorization, Content-Type, Idempotency-Key, X-Request-ID")
				w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
				w.Header().Set("Access-Control-Expose-Headers", "X-Request-ID, Retry-After")
			}
			if r.Method == http.MethodOptions {
				w.WriteHeader(http.StatusNoContent)
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

// RequireOrigin enforces Origin matching on cookie-based state-changing requests.
func RequireOrigin(allowedOrigins []string) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			origin := strings.TrimSpace(r.Header.Get("Origin"))
			if len(allowedOrigins) > 0 && (origin == "" || !slices.Contains(allowedOrigins, origin)) {
				utils.Error(w, http.StatusForbidden, "INVALID_ORIGIN", "Request origin is not allowed.")
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

type AccessSessionValidator interface {
	IsAuthSessionActive(ctx context.Context, userID, sessionID uuid.UUID) (bool, error)
}

func Authenticate(tokenMgr *tokens.Manager, validator AccessSessionValidator) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			authHeader := r.Header.Get("Authorization")
			if !strings.HasPrefix(authHeader, "Bearer ") {
				utils.Error(w, http.StatusUnauthorized, "UNAUTHORIZED", "Authentication required.")
				return
			}
			raw := strings.TrimSpace(strings.TrimPrefix(authHeader, "Bearer "))
			claims, err := tokenMgr.VerifyAccessToken(raw)
			if err != nil {
				utils.Error(w, http.StatusUnauthorized, "UNAUTHORIZED", "Invalid or expired access token.")
				return
			}
			userID, err := uuid.Parse(claims.Subject)
			if err != nil {
				utils.Error(w, http.StatusUnauthorized, "UNAUTHORIZED", "Invalid access token.")
				return
			}
			sessionID, err := uuid.Parse(claims.SessionID)
			if err != nil {
				utils.Error(w, http.StatusUnauthorized, "UNAUTHORIZED", "Invalid access token.")
				return
			}
			if validator != nil {
				active, err := validator.IsAuthSessionActive(r.Context(), userID, sessionID)
				if err != nil {
					utils.Error(w, http.StatusServiceUnavailable, "DEPENDENCY_UNAVAILABLE", "Service temporarily unavailable.")
					return
				}
				if !active {
					utils.Error(w, http.StatusUnauthorized, "UNAUTHORIZED", "Session is revoked or expired.")
					return
				}
			}
			ctx := WithPrincipal(r.Context(), Principal{UserID: userID, SessionID: sessionID})
			next.ServeHTTP(w, r.WithContext(ctx))
		})
	}
}
