#!/usr/bin/env bash
set -euo pipefail

BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
USERNAME="${1:?Usage: login.sh USERNAME}"

read -rsp "Password: " PASSWORD
printf '\n' >&2
PASSWORD_FILE="$(mktemp)"
trap 'rm -f "$PASSWORD_FILE"' EXIT
chmod 600 "$PASSWORD_FILE"
printf '%s' "$PASSWORD" >"$PASSWORD_FILE"
unset PASSWORD

http --print=BbHh --form POST "$BASE_URL/api/v1/auth/token" username="$USERNAME" password=@"$PASSWORD_FILE"
