#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
AUTH_TOKEN="${AUTH_TOKEN:?Set AUTH_TOKEN to the token returned by auth/login.sh}"

http --print=BbHh --json GET "$BASE_URL/api/v1/real-estates" Authorization:"Bearer $AUTH_TOKEN"
