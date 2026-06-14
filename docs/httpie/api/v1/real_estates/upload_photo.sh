#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
AUTH_TOKEN="${AUTH_TOKEN:?Set AUTH_TOKEN to the token returned by auth/login.sh}"
REAL_ESTATE_ID="${1:?Usage: upload_photo.sh REAL_ESTATE_ID IMAGE_FILE}"
IMAGE_FILE="${2:?Usage: upload_photo.sh REAL_ESTATE_ID IMAGE_FILE}"

http --print=BbHh --form POST "$BASE_URL/api/v1/real-estates/$REAL_ESTATE_ID/photos" \
  Authorization:"Bearer $AUTH_TOKEN" \
  "file@$IMAGE_FILE;type=image/jpeg"
