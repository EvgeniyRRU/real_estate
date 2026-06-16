#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
AUTH_TOKEN="${AUTH_TOKEN:?Set AUTH_TOKEN to the token returned by auth/login.sh}"
REAL_ESTATE_ID="${1:?Usage: create_advertisement_generation_job.sh REAL_ESTATE_ID}"

http --print=BbHh --json POST "$BASE_URL/api/v1/real-estates/$REAL_ESTATE_ID/advertisement-generation-jobs" \
  Authorization:"Bearer $AUTH_TOKEN"
