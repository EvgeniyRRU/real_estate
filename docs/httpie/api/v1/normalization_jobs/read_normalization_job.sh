#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
JOB_ID="${1:?Usage: read_normalization_job.sh JOB_ID}"

http --print=BbHh --json GET "$BASE_URL/api/v1/normalization-jobs/$JOB_ID"
