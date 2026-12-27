# Internal HTTP contract for both Samebench workers

[System guide](README.md) · [Index](samebench-index/api.md) · [Recall](samebench-recall/api.md)

Index and Recall each run a small private HTTP listener in their own Python process. Use the same FastAPI router and Prometheus client in both deployments. Start it with the worker event loop. Keep blocking parsing, OCR and CPU-heavy processing off that loop. The only routes are the three GETs below. Disable public ingress, interactive docs, schema endpoints and the default unauthenticated metrics exporter.

## Access

- Require TLS and a dedicated `Authorization: Bearer <service-token>` on every route, including liveness. Provision separate rotatable credentials for each worker and role through a secret manager. Scope the probe principal to `worker:probe` and the scraper to `worker:metrics`. Compare static credentials in constant time against locally loaded secrets. Do not depend on PostgreSQL, RabbitMQ or an external introspection call for these checks.
- Return 401 with `WWW-Authenticate: Bearer` for missing or invalid credentials. Return 403 for valid credentials without the required scope. Authenticate before inspecting dependencies or producing any metrics. Fail closed when credentials are absent. No learner tokens, cookies, query-string tokens or secrets in logs.
- Configure the probe runner and scraper to send the matching header over private TLS. Use a local authenticated probe helper if the platform cannot inject a secret header. Rotate with a short overlap and test all three paths before retiring the old token. Return `Cache-Control: no-store`.

| Route | Scope | 200 response | Unhealthy condition |
|---|---|---|---|
| `GET /health` | `worker:probe` | `{"status":"ok"}` | 503 if the local supervisor has stopped making progress. A blocked event loop times out. No provider or database calls. |
| `GET /ready` | `worker:probe` | `{"status":"ready"}` | 503 while starting, draining, missing required configuration, disconnected from RabbitMQ or unable to use PostgreSQL. Example `{"status":"unavailable","reason":"BROKER_DOWN"}`. |
| `GET /metrics` | `worker:metrics` | Prometheus text, `text/plain; version=0.0.4; charset=utf-8` | Keep local metrics available while unready. Never run a model request or expensive dependency scan on scrape. |

## Worker behavior

Use short, time-bounded background checks with a freshness deadline. Verify schema compatibility, pool access, required queue bindings and active consumers. Start consuming only when prerequisite checks pass. Mark readiness true once subscriptions are active. A full set of busy slots is normal. Bound prefetch and concurrency separately.

- **Index** also checks required extractors, language packs, embedding configuration and the storage configuration needed for its workloads. Pause affected work during an outage and preserve staged checkpoints.
- **Recall** checks all three task handlers and S3 and LLM configuration. An isolated S3 or LLM outage triggers bounded retries for that branch. Keep healthy branches consuming, report degradation in metrics and return 503 if no useful work can run.
- **Both** actively stop new claims when a shared prerequisite fails. HTTP readiness alone cannot unsubscribe RabbitMQ consumers. Keep renewing valid in-flight leases if possible. On shutdown mark unready first, cancel subscriptions, finish committed work, ACK completed deliveries, close unresolved channels for redelivery and stop HTTP last. Reconnect and verify bindings before resuming.

## Example scrape

Each target exposes its own series. The following combines illustrative samples from the two targets.

```text
samebench_worker_ready{worker="recall"} 1
samebench_worker_jobs_total{worker="recall",task="learning_analysis",outcome="retry"} 2
samebench_worker_jobs_total{worker="index",task="index",outcome="completed"} 91
samebench_worker_inflight{worker="index",task="extract"} 2
```

Track queue age, job duration histograms, retries, lease losses, terminal failures, time to report, archive mismatches, memory conflicts and ingestion publication latency. Restrict labels to bounded enums. Exclude session IDs, learner IDs, content, URLs, free-form errors and credentials. Use internal trace IDs in sanitized logs only.

## Acceptance tests for each worker

1. Call each route with no token, an invalid token and a valid wrong-scope token. Expect 401, 401 and 403, with no dependency details.
2. Authenticate with the correct credentials. Check 200, JSON or Prometheus content type and absence of sensitive content.
3. Disconnect the broker. Health stays 200, readiness becomes 503, intake pauses and metrics remain readable. Restore bindings and observe intake resume.
4. Force an isolated provider failure. Check that unrelated work continues and failed work retries only within its budget.
5. Drain while work is running. Verify no new claims and no premature ACK. Run an OCR workload and verify probe responsiveness.

References include [bearer token usage](https://www.rfc-editor.org/rfc/rfc6750), [RabbitMQ acknowledgements](https://www.rabbitmq.com/docs/confirms) and [Prometheus exposition](https://prometheus.io/docs/instrumenting/exposition_formats/).
