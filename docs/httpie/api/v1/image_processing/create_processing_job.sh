#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
AUTH_TOKEN="${AUTH_TOKEN:?Set AUTH_TOKEN to the token returned by auth/login.sh}"
UPLOAD_ID="${1:?Usage: create_processing_job.sh UPLOAD_ID}"

http --print=BbHh --json POST "$BASE_URL/api/v1/uploads/$UPLOAD_ID/processing-jobs" Authorization:"Bearer $AUTH_TOKEN"
