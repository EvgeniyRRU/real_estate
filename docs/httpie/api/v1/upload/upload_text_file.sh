#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
AUTH_TOKEN="${AUTH_TOKEN:?Set AUTH_TOKEN to the token returned by auth/login.sh}"
TEXT_FILE="${1:-notes.txt}"

http --form POST "$BASE_URL/api/v1/upload" Authorization:"Bearer $AUTH_TOKEN" "file@$TEXT_FILE;type=text/plain"
