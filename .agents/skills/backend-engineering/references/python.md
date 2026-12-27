# Python

## Place code by ownership

Use `src/main.py` as the application entry point for a new service. Keep its HTTP adapter under `src/api/` and independent processing code alongside it. A worker can run its own lifecycle without a web framework.

- Aggregate HTTP routes in `api/main.py` and module routes in `api/modules/router.py`. Keep decorators on handler functions in `api/modules/<feature>/handler.py`. Put middleware at the narrowest shared scope.
- Retrieve typed lifespan resources in `api/dependency.py` and inject them through FastAPI `Depends`. Pass ordinary typed parameters into business code. Keep request and framework objects in the HTTP adapter.
- Group related stateless operations as static methods in `service.py` and `repository.py`. Use a standalone function for one independent operation. Give a class a constructor when it owns dependencies, resources or state.
- Raise explicit domain exceptions defined in `error.py`. Preserve causes with `raise ... from exc`. Translate to safe HTTP responses in handlers or classify delivery outcomes in consumers.
- Put structured models in the feature's `schema.py`. Reserve `src/schema/` for shared contracts. Keep local helpers local. Combine tightly related processing components until a separate lifecycle or responsibility warrants a split.

## Type the boundary

Annotate inputs and results. Default to Pydantic models for structured parameters, returns, wire payloads, provider responses and model-generated data. Use native scalars for simple values and enums for closed choices. Use `TypedDict` for tool results that must be ordinary dictionaries. Validate external values before constructing them. Static annotations alone do not validate runtime data.

If a function is branching on whether its caller passed a dictionary or an object, normalize at the entry point and expose one type internally. Limit `Any` to unavoidable dynamic inputs. Avoid repeated shape checks after successful validation.

## Manage resource lifetimes

Keep database pools in `src/database/`. Use parameterized SQL with the project's asynchronous driver. Acquire a connection for the operation and pass the same connection through an atomic write. Use `src/core/` for shared external integrations.

Create reusable HTTPX `AsyncClient` instances, pools and broker connections during `api/lifespan.py` or worker startup. Register cleanup as each resource is acquired. Use `AsyncExitStack` when startup spans several resources. Set timeouts on the client actually performing I/O. Keep mutable request, conversation and stream state per operation.

Use async for network and database I/O. Keep short pure computations synchronous. Move blocking I/O off the loop and isolate substantial CPU work in a bounded executor or worker. Limit in-flight tasks to downstream capacity. Await owned tasks, release resources in `finally` and propagate cancellation.

For new projects use uv with a committed lockfile, Pydantic Settings for startup validation, Ruff, Pyright, pytest and pytest-asyncio. Follow existing tooling when integrating into a repository.
