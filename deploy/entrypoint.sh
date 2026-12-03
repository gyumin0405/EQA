#!/usr/bin/env bash
# Starts the public demo inside its container. Keys arrive as environment variables and are written
# only to files inside the running container (mode 600), never to the image or the data volume.
set -euo pipefail

: "${DEPLOY_API_KEY:?DEPLOY_API_KEY is required (the curator model)}"

umask 077
# eqa.config.secret() reads the project .env; the curator's MCP process finds the Kakao key here.
{
    printf 'DEPLOY_API_KEY=%s\n' "$DEPLOY_API_KEY"
    if [ -n "${KAKAO_REST_API_KEY:-}" ]; then printf 'KAKAO_REST_API_KEY=%s\n' "$KAKAO_REST_API_KEY"; fi
} > /opt/eqa/.env
unset KAKAO_REST_API_KEY

# First start on an empty volume: the snapshot from the image becomes the shared list.
# EQA_RESET_SNAPSHOT=1 replaces it (and forgets every visitor) after a new image.
if [ ! -f /data/app.db ] || [ "${EQA_RESET_SNAPSHOT:-0}" = 1 ]; then
    rm -rf /data/visitors /data/runs /data/public.db
    cp /opt/eqa/snapshot/app.db /data/app.db
    rm -rf /data/posters && cp -r /opt/eqa/snapshot/posters /data/posters
fi
umask 022
mkdir -p /data/work

cd /opt/eqa
# One shared, read-only curator MCP server on loopback (the model loads once); every curator run
# connects to it over HTTP. The app waits for it, and the container stops if it dies.
export EQA_CURATOR_MCP_URL=http://127.0.0.1:8766/mcp
python -X utf8 -m eqa.curator_server --http 8766 &
CURATOR=$!
for _ in $(seq 1 90); do
    curl -s -o /dev/null http://127.0.0.1:8766/mcp && break
    kill -0 "$CURATOR" 2>/dev/null || { echo "curator MCP server failed to start" >&2; exit 1; }
    sleep 1
done
python scripts/setup_hermes_home.py
python -X utf8 -m eqa.web &
APP=$!
wait -n "$CURATOR" "$APP"
exit 1
