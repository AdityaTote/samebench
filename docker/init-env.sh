#!/usr/bin/env bash
set -euo pipefail
umask 077

env_dir=${SAMEBENCH_ENV_DIR:-"$(cd -- "$(dirname -- "$0")/.." && pwd)/env"}
mkdir -p "$env_dir"
lock="$env_dir/.init-lock"
if ! mkdir "$lock"; then
  echo "Cannot lock $env_dir for initialization." >&2
  exit 1
fi
trap 'rm -f "$lock/voice.pem" "$lock/.env.desk" "$lock/.env.index" "$lock/.env.tutor" "$lock/.env.recall"; rmdir "$lock"' EXIT

for service in desk index tutor recall; do
  if [[ -e "$env_dir/.env.$service" || -L "$env_dir/.env.$service" ]]; then
    echo "Refusing to replace existing $env_dir/.env.$service." >&2
    exit 1
  fi
done

openssl genpkey -algorithm ED25519 -out "$lock/voice.pem"
private_key=$(openssl base64 -A -in "$lock/voice.pem")
public_key=$(openssl pkey -in "$lock/voice.pem" -pubout -outform DER | tail -c 32 | openssl base64 -A)

{
  cat <<'EOF'
# Server config
HOST=127.0.0.1
PORT=8080
APP_ENV=development
COOKIE_SECURE=true
CORS_ALLOWED_ORIGINS=http://localhost:3000
TUTOR_SIGNALING_URL=http://localhost:8092/signaling

# Database config
DATABASE_HOST=127.0.0.1
DATABASE_PORT=55432
DATABASE_NAME=samebench
DATABASE_USER=samebench
DATABASE_PASSWORD=samebench_dev

# RabbitMQ config
RABBITMQ_URI=amqp://samebench:samebench_dev@127.0.0.1:55672/

# S3 storage config
AWS_ACCESS_KEY=samebench
AWS_SECRET_KEY=samebench_dev_secret
AWS_REGION=us-east-1
AWS_S3_BUCKET_NAME=samebench-private
AWS_S3_ENDPOINT=http://localhost:59000
AWS_S3_USE_PATH_STYLE=true

# Google OAuth config (optional)
GOOGLE_REDIRECT_URI=http://localhost:3000/auth/google/callback
GOOGLE_LINK_REDIRECT_URI=http://localhost:3000/settings/google/callback
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=

# Auth & signing secrets
EOF
  printf 'ACCESS_TOKEN_SECRET=%s\n' "$(openssl rand -hex 32)"
  printf 'AVATAR_RECEIPT_SECRET=%s\n' "$(openssl rand -hex 32)"
  printf 'VOICE_TOKEN_PRIVATE_KEY_B64=%s\n' "$private_key"
} > "$lock/.env.desk"

{
  cat <<'EOF'
# Server / ops config
PROBE_PORT=8081

# Database config
INDEX_DATABASE_URL=postgresql://samebench:samebench_dev@postgres:5432/samebench

# RabbitMQ config
INDEX_RABBITMQ_URL=amqp://samebench:samebench_dev@rabbitmq:5672/

# S3 storage config
INDEX_S3_ENDPOINT=http://s3:9000
INDEX_S3_BUCKET=samebench-private
AWS_ACCESS_KEY_ID=samebench
AWS_SECRET_ACCESS_KEY=samebench_dev_secret
AWS_DEFAULT_REGION=us-east-1

# AI provider config
INDEX_EMBEDDING_MODEL_PATH=/app/models/e5-base

# Worker ops tokens
EOF
  printf 'INDEX_PROBE_TOKENS=["%s"]\n' "$(openssl rand -hex 32)"
  printf 'INDEX_METRICS_TOKENS=["%s"]\n' "$(openssl rand -hex 32)"
} > "$lock/.env.index"

{
  cat <<'EOF'
# Server / ops config
PROBE_PORT=8092
CORS_ALLOWED_ORIGINS=["http://localhost:3000"]

# Database config
DATABASE_URL=postgresql://samebench:samebench_dev@127.0.0.1:55432/samebench

# AI provider config
EMBEDDING_MODEL_PATH=/app/models/e5-base
SARVAM_API_KEY=

# Auth & worker ops tokens
EOF
  printf 'VOICE_TOKEN_PUBLIC_KEY_B64=%s\n' "$public_key"
  printf 'WORKER_PROBE_TOKEN=%s\n' "$(openssl rand -hex 32)"
  printf 'WORKER_METRICS_TOKEN=%s\n' "$(openssl rand -hex 32)"
} > "$lock/.env.tutor"

{
  cat <<'EOF'
# Server / ops config
OPS_PORT=8091
PROBE_PORT=8091

# Database config
DATABASE_URL=postgresql://samebench:samebench_dev@postgres:5432/samebench

# RabbitMQ config
RABBITMQ_URI=amqp://samebench:samebench_dev@rabbitmq:5672/

# S3 storage config
AWS_ACCESS_KEY=samebench
AWS_SECRET_KEY=samebench_dev_secret
AWS_REGION=us-east-1
AWS_S3_ENDPOINT=http://s3:9000
AWS_S3_USE_PATH_STYLE=true

# AI provider config (Sarvam API key)
LLM_API_KEY=

# Worker ops tokens
EOF
  printf 'WORKER_PROBE_TOKEN=%s\n' "$(openssl rand -hex 32)"
  printf 'WORKER_METRICS_TOKEN=%s\n' "$(openssl rand -hex 32)"
} > "$lock/.env.recall"

for service in desk index tutor recall; do
  mv "$lock/.env.$service" "$env_dir/.env.$service"
done
printf 'Created the four private env files in %s.\n' "$env_dir"
