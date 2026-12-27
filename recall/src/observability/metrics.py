"""Prometheus metrics with bounded enum labels only (no learner/session identifiers)."""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)


class RecallMetrics:
    """Isolated Prometheus registry owned by one Recall worker process."""

    WORKER_LABEL = "recall"

    def __init__(self) -> None:
        self.registry = CollectorRegistry(auto_describe=True)
        self.ready = Gauge(
            "samebench_worker_ready",
            "Whether Recall is ready to consume new work.",
            labelnames=("worker",),
            registry=self.registry,
        )
        self.inflight = Gauge(
            "samebench_worker_inflight",
            "Current in-flight Recall tasks by task type.",
            labelnames=("worker", "task"),
            registry=self.registry,
        )
        self.jobs_total = Counter(
            "samebench_worker_jobs_total",
            "Processed Recall job outcomes.",
            labelnames=("worker", "task", "outcome"),
            registry=self.registry,
        )
        self.job_duration_seconds = Histogram(
            "samebench_worker_job_duration_seconds",
            "End-to-end execution duration for Recall jobs.",
            labelnames=("worker", "task"),
            buckets=(0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0),
            registry=self.registry,
        )
        self.queue_age_seconds = Histogram(
            "samebench_worker_queue_age_seconds",
            "Seconds between job scheduling and claim.",
            labelnames=("worker", "task"),
            buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 15.0, 30.0, 60.0, 300.0),
            registry=self.registry,
        )
        self.time_to_report_seconds = Histogram(
            "samebench_recall_time_to_report_seconds",
            "Seconds from session ended_at to committed study report.",
            labelnames=("worker",),
            buckets=(1.0, 5.0, 10.0, 30.0, 60.0, 120.0, 300.0, 600.0),
            registry=self.registry,
        )
        self.lease_losses_total = Counter(
            "samebench_worker_lease_losses_total",
            "Lost or expired worker leases detected before commit.",
            labelnames=("worker", "task"),
            registry=self.registry,
        )
        self.archive_mismatches_total = Counter(
            "samebench_recall_archive_mismatches_total",
            "S3 archive verification mismatches detected during read-back.",
            labelnames=("worker",),
            registry=self.registry,
        )
        self.memory_conflicts_total = Counter(
            "samebench_recall_memory_conflicts_total",
            "Optimistic revision conflicts encountered while merging teaching memory.",
            labelnames=("worker",),
            registry=self.registry,
        )
        self.dependency_degraded = Gauge(
            "samebench_worker_dependency_degraded",
            "Whether a task dependency (storage or llm) is currently degraded.",
            labelnames=("worker", "dependency"),
            registry=self.registry,
        )
        self.set_ready(False)

    def set_ready(self, is_ready: bool) -> None:
        self.ready.labels(worker=self.WORKER_LABEL).set(1 if is_ready else 0)

    def inc_outcome(self, task: str, outcome: str) -> None:
        self.jobs_total.labels(worker=self.WORKER_LABEL, task=task, outcome=outcome).inc()

    def inc_lease_loss(self, task: str) -> None:
        self.lease_losses_total.labels(worker=self.WORKER_LABEL, task=task).inc()

    def inc_archive_mismatch(self) -> None:
        self.archive_mismatches_total.labels(worker=self.WORKER_LABEL).inc()

    def inc_memory_conflict(self) -> None:
        self.memory_conflicts_total.labels(worker=self.WORKER_LABEL).inc()

    def set_dependency_degraded(self, dependency: str, degraded: bool) -> None:
        self.dependency_degraded.labels(worker=self.WORKER_LABEL, dependency=dependency).set(
            1 if degraded else 0
        )

    def render(self) -> tuple[bytes, str]:
        return generate_latest(self.registry), CONTENT_TYPE_LATEST
