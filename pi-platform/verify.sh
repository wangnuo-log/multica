#!/bin/sh
# Use the site's trust chain. Limit self-signed checks to loopback.
set -eu
url=${1:?Usage: verify.sh https://host}
case "$url" in
  https://localhost:13130|https://127.0.0.1:13130) set -- -k ;;
  https://*) set -- ;;
  *) exit 2 ;;
esac
for pair in login:200 api/me:401 docs/calendar:302 docs/projects:302 docs/chat-files:302; do
  path=${pair%:*}
  code=$(curl "$@" --max-time 15 -sS -o /dev/null -w '%{http_code}' "$url/$path")
  printf '%s %s\n' "$path" "$code"
  test "$code" = "${pair#*:}"
done
