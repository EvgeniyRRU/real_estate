#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
TEXT_FILE="${1:-notes.txt}"

http --form POST "$BASE_URL/api/v1/upload" "file@$TEXT_FILE;type=text/plain"
