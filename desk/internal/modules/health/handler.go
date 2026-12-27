package health

import (
	"context"
	"net/http"
	"time"

	"desk/internal/utils"

	"github.com/go-chi/chi/v5"
)

type Pinger interface {
	Ping(ctx context.Context) error
}

type Handler struct {
	db     Pinger
	broker Pinger
}

func NewHandler(db, broker Pinger) *Handler {
	return &Handler{db: db, broker: broker}
}

func (h *Handler) RegisterRoutes(r chi.Router) {
	r.Get("/api/health", h.Health)
	r.Get("/api/ready", h.Ready)
}

func (h *Handler) Health(w http.ResponseWriter, r *http.Request) {
	utils.Success(w, http.StatusOK, "Desk is running.", map[string]string{
		"service": "up",
	})
}

func (h *Handler) Ready(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
	defer cancel()

	if err := h.db.Ping(ctx); err != nil {
		utils.Error(w, http.StatusServiceUnavailable, "DEPENDENCY_UNAVAILABLE", "Service temporarily unavailable.")
		return
	}
	if err := h.broker.Ping(ctx); err != nil {
		utils.Error(w, http.StatusServiceUnavailable, "DEPENDENCY_UNAVAILABLE", "Service temporarily unavailable.")
		return
	}
	utils.Success(w, http.StatusOK, "Desk is ready.", map[string]string{
		"service":  "up",
		"database": "up",
		"rabbitmq": "up",
	})
}
