# Python

## Place code by ownership

Use `src/main.py` as the application entry point for a new service. Import `create_app`, instantiate `app = create_app()`, and pass `app` directly to `uvicorn.run(app, ...)` rather than a string import path with `factory=True`. Keep its HTTP adapter under `src/api/` and independent processing code alongside it. A worker can run its own lifecycle without a web framework.

- Put Python imports at module scope, never inside functions or methods. Guard optional imports at module scope or isolate them in their own adapter or entry point. Use module-level `TYPE_CHECKING` guards for typing-only imports. (The one narrow exception is PEP 562 `__getattr__` lazy re-exports inside a package `__init__.py` to avoid circular imports.)
- Put reusable external provider clients (HTTPX, LLM, broker, storage) in `src/core/`, shared cross-feature orchestration (such as a structured-output `LLMService` accepting prompt, content, and target Pydantic model) in `src/service/`, and logging/metrics in `src/observability/`. Initialize configuration, clients, and root services once in `lifespan.py` and inject them downstream.
- Organize workers around `handler.py` for delivery validation and acknowledgement, `service.py` for job orchestration, and `repository.py` for durable state. Keep lifecycle setup in `main.py`. Put only shared, stateless helpers in `utils.py`; keep feature-specific helpers with their owner. Once `worker/` grows beyond a few files, group it by lifecycle responsibility instead of keeping it flat: `worker/delivery/` (`consumer.py`, `handler.py`, `outbox.py`, `reaper.py`), `worker/execution/` (`service.py`, `repository.py`), and `worker/tasks/<task>/`, leaving only `main.py`, `schema.py`, `error.py`, and shared `utils.py` at the worker root.
- Forbid cross-task imports between sibling tasks. Promote shared helpers to `worker/utils.py` and shared types or services to `src/service/` or `worker/schema.py`.
- In `service.py`, place the `*Service` class at the top so the public contract and entry flow read immediately; place pure, stateless domain helpers (validation, formatting, rendering, merging) below the class so unit tests can exercise them without mocking I/O.
- Aggregate HTTP routes in `api/main.py` and module routes in `api/modules/router.py`. Keep decorators on handler functions in `api/modules/<feature>/handler.py`. Put middleware at the narrowest shared scope.
- Retrieve typed lifespan resources in `api/dependency.py` and inject them through FastAPI `Depends`. Pass ordinary typed parameters into business code. Keep request and framework objects in the HTTP adapter.
- Group related stateless operations as static methods in `service.py` and `repository.py`. Use a standalone function for one independent operation. Give a class a constructor when it owns dependencies, resources or state.
- Raise explicit domain exceptions defined in `error.py`. Preserve causes with `raise ... from exc`. Translate to safe HTTP responses in handlers or classify delivery outcomes in consumers.
- Put structured models in the feature's `schema.py`. Reserve `src/schema/` for shared contracts. Keep local helpers local. Combine tightly related processing components until a separate lifecycle or responsibility warrants a split.

## Control package exports

Treat each package directory as a module boundary. Replace empty `__init__.py` files with explicit imports and `__all__` exposing only the intended public surface (keeping private helpers, regexes, and prompt loaders unexported). When a top-level package re-exports a heavy factory or orchestrator (such as `src/api/__init__.py` -> `create_app` or `src/worker/__init__.py` -> `Worker`), guard it with `TYPE_CHECKING` plus PEP 562 `__getattr__` lazy loading so importing a lightweight submodule never triggers circular imports or pulls in the entire runtime graph.

## Type the boundary

Annotate inputs and results. Default to Pydantic models for structured parameters, returns, wire payloads, provider responses and model-generated data. Use native scalars for simple values and enums for closed choices. Use `TypedDict` for tool results that must be ordinary dictionaries. Validate external values before constructing them. Static annotations alone do not validate runtime data.

If a function is branching on whether its caller passed a dictionary or an object, normalize at the entry point and expose one type internally. Limit `Any` to unavoidable dynamic inputs. Avoid repeated shape checks after successful validation.

## Manage resource lifetimes

Keep database pools in `src/database/`. Use parameterized SQL with the project's asynchronous driver. Acquire a connection for the operation and pass the same connection through an atomic write. For `asyncpg`, define one alias (`type DbConnection = asyncpg.Connection | asyncpg.pool.PoolConnectionProxy`) in `src/database/pool.py` so Pyright accepts both direct and pooled connections, and cast SQL parameters explicitly when reused inside `CASE WHEN $n IS NOT NULL` checks (avoiding `AmbiguousParameterError`). Wrap untyped async SDK context managers (such as `aioboto3`'s `session.client(...)`) behind a narrow typed boundary in `src/core/`.

Create reusable HTTPX `AsyncClient` instances, pools and broker connections during `api/lifespan.py` or worker startup. Register cleanup as each resource is acquired. Use `AsyncExitStack` when startup spans several resources. Set timeouts on the client actually performing I/O. Keep mutable request, conversation and stream state per operation.

Use async for network and database I/O. Keep short pure computations synchronous. Move blocking I/O off the loop and isolate substantial CPU work in a bounded executor or worker. Limit in-flight tasks to downstream capacity. Await owned tasks, release resources in `finally` and propagate cancellation.

For new projects use uv with a committed lockfile, Pydantic Settings for startup validation, Ruff (with `known-first-party = ["src"]` so `I001` keeps third-party and local imports separated), Pyright, pytest and pytest-asyncio. Follow existing tooling when integrating into a repository.
