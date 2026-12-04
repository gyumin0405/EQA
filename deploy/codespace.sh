#!/usr/bin/env bash
# Run the public demo inside a GitHub Codespace (docs/deploy.md, "Codespaces").
#   bash deploy/codespace.sh          build if needed, start, make port 8765 public, print the address
#   bash deploy/codespace.sh stop     stop the demo container (the Codespace keeps running)
# Needs deploy/data (the snapshot, not in git) and deploy/.env (keys, not in git) copied in first.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "${1:-}" = "stop" ]; then
  docker rm -f eqa >/dev/null 2>&1 || true
  echo "stopped"
  exit 0
fi

[ -f deploy/data/app.db ] || { echo "deploy/data/app.db is missing: copy the snapshot in first" >&2; exit 1; }
[ -f deploy/.env ] || { echo "deploy/.env is missing: copy the keys in first" >&2; exit 1; }

if [ "${REBUILD:-}" = "1" ] || ! docker image inspect eqa-demo >/dev/null 2>&1; then
  docker build -t eqa-demo .
fi

# The Codespaces proxy may show every visitor as one address: keep the per-address cap out of the way
# unless deploy/.env sets it (the per-browser cap still holds).
extra=()
grep -q '^EQA_QUESTIONS_PER_ADDRESS=' deploy/.env || extra+=(-e EQA_QUESTIONS_PER_ADDRESS=1000)

docker rm -f eqa >/dev/null 2>&1 || true
docker run -d --name eqa --restart unless-stopped \
  --env-file deploy/.env -e EQA_TRUST_PROXY=1 "${extra[@]}" \
  -p 8765:8765 -v eqa-data:/data eqa-demo >/dev/null

echo -n "starting"
for _ in $(seq 1 90); do
  if curl -fs http://127.0.0.1:8765/api/health >/dev/null 2>&1; then break; fi
  echo -n "."; sleep 2
done
echo
curl -fs http://127.0.0.1:8765/api/health >/dev/null || { docker logs --tail 50 eqa; exit 1; }

if [ -n "${CODESPACE_NAME:-}" ]; then
  gh codespace ports visibility 8765:public -c "$CODESPACE_NAME" >/dev/null 2>&1 \
    || echo "Could not make the port public from here: Ports tab > 8765 > right click > Port Visibility > Public"
  url="https://${CODESPACE_NAME}-8765.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
else
  url="http://127.0.0.1:8765"
fi
echo "EQA demo: $url"
if command -v qrencode >/dev/null 2>&1; then qrencode -t ansiutf8 "$url"; fi
