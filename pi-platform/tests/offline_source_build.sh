#!/bin/bash
# macOS, local caches only. Run from the fork root, never an installed site.
set -euo pipefail
: "${WEB_DEPS:?root of a matching pnpm installation}"
: "${FONT_FIXTURE:?absolute path to local Next font fixture}"
: "${GO_MODULE_VOLUME:?existing Docker volume containing Go modules}"
ref=$(git rev-parse --verify "${1:-HEAD}^{commit}")
image=${GO_IMAGE:-golang:1.26}
docker volume inspect "$GO_MODULE_VOLUME" >/dev/null
docker image inspect "$image" >/dev/null
test -f "$FONT_FIXTURE"
out=$(mktemp -d /tmp/pi-source.XXXXXXXX)
echo "$out"
mkdir "$out/src" "$out/bin"
git archive "$ref" server apps/web packages package.json pnpm-lock.yaml pnpm-workspace.yaml |
  tar xf - -C "$out/src"
cd "$out/src"
cmp pnpm-lock.yaml "$WEB_DEPS/pnpm-lock.yaml"
{
  echo "$ref"
  node -v
  docker image inspect --format '{{.Id}}' "$image"
  shasum -a 256 pnpm-lock.yaml server/go.sum "$FONT_FIXTURE"
} > "$out/inputs"
docker run --pull=never --rm --network none \
  -v "$GO_MODULE_VOLUME:/go/pkg/mod:ro" -v "$out/src/server:/src:ro" \
  -v "$out/bin:/out" -w /src -e GOPROXY=off -e GOTOOLCHAIN=local -e CGO_ENABLED=0 \
  "$image" bash -ec '
    go version
    go build -o /out/server ./cmd/server
    go build -o /out/migrate ./cmd/migrate
    go test -c -o /out/server.test ./cmd/server
    go test -c -o /out/meetings.test ./internal/meetings
    go version -m /out/server
  ' >"$out/go.log" 2>&1
for modules in "$WEB_DEPS"/{node_modules,apps/web/node_modules,packages/*/node_modules}; do
  cp -cR "$modules" "${modules#"$WEB_DEPS/"}"
done
(
  cd apps/web
  export NEXT_TELEMETRY_DISABLED=1 NEXT_FONT_GOOGLE_MOCKED_RESPONSES="$FONT_FIXTURE"
  export STANDALONE=true WEB_BUILD_LOW_MEMORY=1 NODE_OPTIONS=--max-old-space-size=6144
  sandbox-exec -p '(version 1)(allow default)(deny network-outbound (remote ip "*:*"))(allow network-outbound (remote ip "localhost:*"))' \
    node_modules/.bin/next build --webpack > "$out/web.log" 2>&1
  cp -cR .next/static .next/standalone/apps/web/.next/
  cp -cR public .next/standalone/apps/web/
)
cd "$out"
shasum -a 256 bin/* src/apps/web/.next/{BUILD_ID,standalone/apps/web/server.js} > SHA256SUMS
shasum -a 256 -c SHA256SUMS
