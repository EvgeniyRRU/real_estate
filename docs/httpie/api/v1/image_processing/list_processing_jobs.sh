#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
UPLOAD_ID="${1:?Usage: list_processing_jobs.sh UPLOAD_ID}"

http --print=BbHh --json GET "$BASE_URL/api/v1/uploads/$UPLOAD_ID/processing-jobs"
