package rabbitmq

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"time"

	amqp "github.com/rabbitmq/amqp091-go"
)

var (
	ErrUnavailable = errors.New("rabbitmq unavailable")
	ErrUnroutable  = errors.New("message unroutable")
	ErrNotAcked    = errors.New("publish not confirmed by broker")
)

type Config struct {
	URI            string
	WorkExchange   string
	EventsExchange string
	IngestQueue    string
	IngestRouteKey string
}

type Client struct {
	cfg     Config
	mu      sync.Mutex
	conn    *amqp.Connection
	pubCh   *amqp.Channel
	confirm chan amqp.Confirmation
	returns chan amqp.Return
}

func New(cfg Config) (*Client, error) {
	c := &Client{cfg: cfg}
	if err := c.reconnectLocked(); err != nil {
		return nil, err
	}
	return c, nil
}

// NewLazy creates a client that connects on first Ping/Publish (lets Desk start even if RabbitMQ is temporarily down).
func NewLazy(cfg Config) *Client {
	return &Client{cfg: cfg}
}

func (c *Client) reconnectLocked() error {
	c.closeLocked()

	conn, err := amqp.DialConfig(c.cfg.URI, amqp.Config{
		Dial: amqp.DefaultDial(5 * time.Second),
	})
	if err != nil {
		return fmt.Errorf("%w: %v", ErrUnavailable, err)
	}
	ch, err := conn.Channel()
	if err != nil {
		_ = conn.Close()
		return fmt.Errorf("%w: open channel: %v", ErrUnavailable, err)
	}

	// Declare durable topology matching docs/contracts.md.
	if err := ch.ExchangeDeclare(c.cfg.WorkExchange, "direct", true, false, false, false, nil); err != nil {
		_ = ch.Close()
		_ = conn.Close()
		return fmt.Errorf("declare work exchange: %w", err)
	}
	if err := ch.ExchangeDeclare(c.cfg.EventsExchange, "topic", true, false, false, false, nil); err != nil {
		_ = ch.Close()
		_ = conn.Close()
		return fmt.Errorf("declare events exchange: %w", err)
	}
	if _, err := ch.QueueDeclare(c.cfg.IngestQueue, true, false, false, false, amqp.Table{
		"x-queue-type": "quorum",
	}); err != nil {
		_ = ch.Close()
		_ = conn.Close()
		return fmt.Errorf("declare ingest queue: %w", err)
	}
	if err := ch.QueueBind(c.cfg.IngestQueue, c.cfg.IngestRouteKey, c.cfg.WorkExchange, false, nil); err != nil {
		_ = ch.Close()
		_ = conn.Close()
		return fmt.Errorf("bind ingest queue: %w", err)
	}

	if err := ch.Confirm(false); err != nil {
		_ = ch.Close()
		_ = conn.Close()
		return fmt.Errorf("enable publisher confirms: %w", err)
	}

	c.conn = conn
	c.pubCh = ch
	c.confirm = ch.NotifyPublish(make(chan amqp.Confirmation, 1))
	c.returns = ch.NotifyReturn(make(chan amqp.Return, 1))
	return nil
}

func (c *Client) ensureLocked() error {
	if c.conn == nil || c.conn.IsClosed() || c.pubCh == nil || c.pubCh.IsClosed() {
		return c.reconnectLocked()
	}
	return nil
}

func (c *Client) closeLocked() {
	if c.pubCh != nil {
		_ = c.pubCh.Close()
		c.pubCh = nil
	}
	if c.conn != nil {
		_ = c.conn.Close()
		c.conn = nil
	}
	c.confirm = nil
	c.returns = nil
}

func (c *Client) Ping(ctx context.Context) error {
	c.mu.Lock()
	defer c.mu.Unlock()
	if err := c.ensureLocked(); err != nil {
		return err
	}
	if ctx.Err() != nil {
		return ctx.Err()
	}
	return nil
}

type Message struct {
	Exchange      string
	RoutingKey    string
	MessageID     string
	CorrelationID string
	Body          []byte
	Mandatory     bool
}

func (c *Client) Publish(ctx context.Context, msg Message) error {
	c.mu.Lock()
	defer c.mu.Unlock()

	if err := c.ensureLocked(); err != nil {
		return err
	}

	// Drain stale buffered notifications before publishing.
	for len(c.returns) > 0 {
		<-c.returns
	}
	for len(c.confirm) > 0 {
		<-c.confirm
	}

	err := c.pubCh.PublishWithContext(
		ctx,
		msg.Exchange,
		msg.RoutingKey,
		msg.Mandatory,
		false,
		amqp.Publishing{
			ContentType:   "application/json",
			DeliveryMode:  amqp.Persistent,
			MessageId:     msg.MessageID,
			CorrelationId: msg.CorrelationID,
			Timestamp:     time.Now().UTC(),
			Body:          msg.Body,
		},
	)
	if err != nil {
		c.closeLocked()
		return fmt.Errorf("publish: %w", err)
	}

	returned := false
	select {
	case <-ctx.Done():
		return ctx.Err()
	case conf, ok := <-c.confirm:
		if !ok {
			c.closeLocked()
			return ErrUnavailable
		}
		select {
		case <-c.returns:
			returned = true
		default:
		}
		if returned {
			return ErrUnroutable
		}
		if !conf.Ack {
			return ErrNotAcked
		}
	}
	return nil
}

func (c *Client) Close() error {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.closeLocked()
	return nil
}
