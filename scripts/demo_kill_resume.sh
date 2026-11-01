#!/usr/bin/env bash
# Kill-and-resume demo (spec 8.3): start a question, kill the API mid-run, restart it, and
# finish the run from its last Postgres checkpoint.
#   EMAIL=... PASSWORD=... ./scripts/demo_kill_resume.sh
set -euo pipefail
API=${API:-http://localhost:8000}
JAR=$(mktemp)
curl -s -c "$JAR" -H 'content-type: application/json' \
  -d "{\"email\": \"${EMAIL:?set EMAIL}\", \"password\": \"${PASSWORD:?set PASSWORD}\"}" \
  "$API/api/v1/auth/login" >/dev/null
echo "1. Asking (streaming events)..."
curl -sN -b "$JAR" -H 'content-type: application/json' \
  -d '{"question": "What was Apple'"'"'s operating margin in fiscal 2024?"}' \
  "$API/api/v1/ask" > /tmp/demo-events.txt &
sleep "${KILL_AFTER_S:-6}"
RUN=$(grep -m1 '"run_id"' /tmp/demo-events.txt | sed -E 's/.*"run_id":"([^"]+)".*/\1/')
echo "   run $RUN: $(grep -c '^event:' /tmp/demo-events.txt) events so far"
echo "2. Killing the API mid-run..."
docker compose kill api >/dev/null
echo "3. Restarting the API (startup marks the orphaned run resumable)..."
docker compose up -d --wait api >/dev/null
curl -s -c "$JAR" -H 'content-type: application/json' \
  -d "{\"email\": \"$EMAIL\", \"password\": \"$PASSWORD\"}" "$API/api/v1/auth/login" >/dev/null
echo "   status: $(curl -s -b "$JAR" "$API/api/v1/runs/$RUN" | sed -E 's/.*"status":"([^"]+)".*/\1/')"
echo "4. Resuming from the last checkpoint..."
curl -sN -b "$JAR" -H 'content-type: application/json' -d '{}' "$API/api/v1/runs/$RUN/resume" \
  | grep '^event:' | sed 's/^/   /'
echo "   final status: $(curl -s -b "$JAR" "$API/api/v1/runs/$RUN" | sed -E 's/.*"status":"([^"]+)".*/\1/')"
