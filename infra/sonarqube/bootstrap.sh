#!/usr/bin/env bash
# One-time SonarQube setup after the first `docker compose up`:
#   1. replace the default admin password,
#   2. create a dedicated, non-admin `repoinsight-worker` user with only the
#      "Execute Analysis" + "Create Projects" global permissions,
#   3. print a token for that user, to put in .env as SONAR_TOKEN.
#
# Usage:  SONAR_ADMIN_PASSWORD='<new strong password>' infra/sonarqube/bootstrap.sh
# Idempotent: safe to re-run (generates a new token each time).
set -euo pipefail

SONAR_URL="${SONAR_URL:-http://localhost:9000}"
NEW_PW="${SONAR_ADMIN_PASSWORD:?set SONAR_ADMIN_PASSWORD (the new admin password)}"
WORKER=repoinsight-worker

api() {  # api <auth-password> <method> <path> [curl args...]
  local pw=$1 method=$2 path=$3; shift 3
  curl -fsS -u "admin:${pw}" -X "$method" "${SONAR_URL}${path}" "$@"
}

until curl -fsS "${SONAR_URL}/api/system/status" | grep -q '"status":"UP"'; do
  echo "waiting for SonarQube at ${SONAR_URL}..." >&2; sleep 5
done

# 1. Admin password: change it only if the factory default still works.
if api admin GET /api/authentication/validate | grep -q '"valid":true'; then
  api admin POST /api/users/change_password \
    --data-urlencode login=admin \
    --data-urlencode previousPassword=admin \
    --data-urlencode "password=${NEW_PW}" >/dev/null
  echo "admin password changed" >&2
fi
api "$NEW_PW" GET /api/authentication/validate | grep -q '"valid":true' \
  || { echo "SONAR_ADMIN_PASSWORD does not match the admin account" >&2; exit 1; }

# 2. Worker user (random password: it only ever authenticates with tokens).
if ! api "$NEW_PW" GET "/api/users/search?q=${WORKER}" | grep -q "\"login\":\"${WORKER}\""; then
  api "$NEW_PW" POST /api/users/create \
    --data-urlencode "login=${WORKER}" \
    --data-urlencode "name=RepoInsight worker" \
    --data-urlencode "password=$(head -c 32 /dev/urandom | base64 | tr -d '/+=')Aa1!" >/dev/null
  echo "user ${WORKER} created" >&2
fi
for perm in scan provisioning; do
  api "$NEW_PW" POST /api/permissions/add_user \
    --data-urlencode "login=${WORKER}" --data-urlencode "permission=${perm}" >/dev/null
done

# 3. Token for the worker.
token_name="worker-$(date +%Y%m%d-%H%M%S)-$(head -c 4 /dev/urandom | od -An -tx1 | tr -d " \n")"
api "$NEW_PW" POST /api/user_tokens/generate \
  --data-urlencode "login=${WORKER}" --data-urlencode "name=${token_name}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])'
echo "^ put this in .env as SONAR_TOKEN, then: docker compose up -d worker" >&2
