package service

import (
	"context"
	"log/slog"
	"os"
	"testing"
	"time"

	"desk/internal/lib/rabbitmq"
	"github.com/jackc/pgx/v5/pgxpool"
	amqp "github.com/rabbitmq/amqp091-go"
)

// Tests real broker routing against an isolated DB seeded by Tutor's lifecycle test.
func TestTutorCompletionRouting(t *testing.T) {
	dsn, uri := os.Getenv("TUTOR_TEST_DATABASE_URL"), os.Getenv("TUTOR_TEST_RABBITMQ_URI")
	if dsn == "" || uri == "" {
		t.Skip("requires isolated Tutor test database and RabbitMQ")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	publisher, err := rabbitmq.New(rabbitmq.Config{
		URI: uri, WorkExchange: "samebench.work", EventsExchange: "samebench.events",
		IngestQueue: "ingest.work.v1", IngestRouteKey: "source.ingestion.v1",
	})
	if err != nil {
		t.Fatal(err)
	}
	defer publisher.Close()
	relay := NewOutboxRelay(OutboxParams{
		Pool: pool, Publisher: publisher, Logger: slog.Default(), PollInterval: time.Second,
		BatchSize: 100, LeaseDuration: 30 * time.Second, WorkExchange: "samebench.work",
	})
	var pending int
	err = pool.QueryRow(ctx, "SELECT count(*) FROM outbox_events WHERE routing_key='session.completed.v1' AND published_at IS NULL").Scan(&pending)
	if err != nil || pending == 0 {
		t.Fatalf("Tutor completion events missing: %d, %v", pending, err)
	}
	published, err := relay.DispatchOnce(ctx)
	if err != nil || published != 0 {
		t.Fatalf("unroutable completion marked published: %d, %v", published, err)
	}
	conn, err := amqp.Dial(uri)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	channel, err := conn.Channel()
	if err != nil {
		t.Fatal(err)
	}
	defer channel.Close()
	queue, err := channel.QueueDeclare("recall.sessions.v1", true, false, false, false, amqp.Table{"x-queue-type": "quorum"})
	if err != nil {
		t.Fatal(err)
	}
	if err := channel.QueueBind(queue.Name, "session.completed.v1", "samebench.events", false, nil); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, "UPDATE outbox_events SET available_at=clock_timestamp() WHERE routing_key='session.completed.v1' AND published_at IS NULL"); err != nil {
		t.Fatal(err)
	}
	published, err = relay.DispatchOnce(ctx)
	if err != nil || published != pending {
		t.Fatalf("completion retry: %d of %d, %v", published, pending, err)
	}
	message, ok, err := channel.Get(queue.Name, false)
	if err != nil || !ok || message.CorrelationId == "" || message.MessageId == "" {
		t.Fatalf("missing correlated delivery: %t, %v", ok, err)
	}
	// Preserve delivery for the Recall consumer test.
	if err := message.Nack(false, true); err != nil {
		t.Fatal(err)
	}
}
