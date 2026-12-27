# syntax=docker/dockerfile:1
FROM golang:1.27.4-bookworm AS build
WORKDIR /build
COPY desk/go.mod desk/go.sum ./
RUN --mount=type=cache,target=/go/pkg/mod go mod download
COPY desk/cmd ./cmd
COPY desk/internal ./internal
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/desk ./cmd/desk

FROM alpine:3.23
WORKDIR /app
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=build /out/desk /usr/local/bin/desk
USER 10001:10001
ENTRYPOINT ["desk"]
