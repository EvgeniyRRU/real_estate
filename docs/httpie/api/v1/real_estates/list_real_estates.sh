#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"

http --print=BbHh --json GET "$BASE_URL/api/v1/real-estates"
