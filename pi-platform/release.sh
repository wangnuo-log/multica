#!/bin/sh
# Package committed files only. The destination is a new directory outside Git.
set -eu
umask 077
cd "$(dirname "$0")/.."
out=${1:?Usage: release.sh NEW_ABSOLUTE_DIRECTORY}
case "$out" in /*) ;; *) exit 2 ;; esac
rev=$(git rev-parse HEAD)
image=pi-workbench:$(git rev-parse --short=12 HEAD)
mkdir "$out"
git archive -o "$out/source.tar" "$rev" pi-platform LICENSE NOTICE README_PI.md
mkdir "$out/build"
tar -xf "$out/source.tar" -C "$out/build"
docker build --build-arg "PI_PYTHON_BASE=${PI_PYTHON_BASE:-python:3.12-slim}" \
  --label "org.opencontainers.image.revision=$rev" -t "$image" "$out/build/pi-platform"
docker run --network none --rm -v "$out/build/pi-platform:/suite:ro" "$image" \
  python -B -m unittest discover -s /suite/tests
docker save -o "$out/workbench.tar" "$image"
cd "$out"
printf 'PI_CHAT_IMAGE=%s\nPI_REVISION=%s\n' "$image" "$rev" > release.env
docker image inspect "$image" --format '{{.Id}} {{.Os}}/{{.Architecture}}' > image.id
shasum -a 256 source.tar workbench.tar release.env image.id > SHA256SUMS
shasum -a 256 -c SHA256SUMS
