"""Reusable HTTPX AsyncClient factory."""

from __future__ import annotations

import httpx


def create_http_client(timeout_seconds: float) -> httpx.AsyncClient:
    """Create a pooled async HTTP client with explicit timeouts."""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_seconds, connect=10.0),
        limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        follow_redirects=False,
    )
