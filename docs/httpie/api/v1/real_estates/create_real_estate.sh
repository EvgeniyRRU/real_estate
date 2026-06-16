#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
AUTH_TOKEN="${AUTH_TOKEN:?Set AUTH_TOKEN to the token returned by auth/login.sh}"
NAME="${1:-Smoke Test Apartment}"

http --print=BbHh --json POST "$BASE_URL/api/v1/real-estates" name="$NAME" Authorization:"Bearer $AUTH_TOKEN"
