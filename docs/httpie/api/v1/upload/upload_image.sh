#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
IMAGE_FILE="${1:?Usage: upload_image.sh IMAGE_FILE}"

http --form POST "$BASE_URL/api/v1/upload" "file@$IMAGE_FILE;type=image/jpeg"
