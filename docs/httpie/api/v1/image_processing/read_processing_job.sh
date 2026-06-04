#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
JOB_ID="${1:-1}"

http --json GET "$BASE_URL/api/v1/processing-jobs/$JOB_ID"
