.PHONY: help run build fmt vet test test-integration sqlc clean

SQLC_MODULES := auth profile workspaces sources sessions results usage
BIN := bin/desk

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-18s %s\n", $$1, $$2}'

run: ## Run Desk HTTP server locally
	go run ./cmd/desk

build: ## Build Desk binary to bin/desk
	@mkdir -p bin
	go build -o $(BIN) ./cmd/desk

fmt: ## Format Go sources
	gofmt -w cmd internal

vet: ## Run go vet
	go vet ./...

test: ## Run unit tests with race detector
	go test -race ./...

test-integration: ## Run live integration tests against Compose services
	DESK_INTEGRATION=1 go test -race -v ./internal/server -run TestDeskIntegration

sqlc: ## Regenerate sqlc repositories for all modules
	@for m in $(SQLC_MODULES); do \
		echo "sqlc generate: $$m"; \
		(cd internal/modules/$$m && sqlc generate -f sqlc.yaml) || exit 1; \
	done

clean: ## Remove build artifacts
	rm -rf bin
