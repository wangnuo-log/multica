#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
dest=${1:?output directory}
names=()
for service in postgres backend frontend gateway document-renderer workbench; do
    source="pi-release/$service:20261218.1"
    if [[ $service == workbench ]]; then source=${WORKBENCH_IMAGE:?set WORKBENCH_IMAGE}; fi
    id=$(docker image inspect "$source" -f '{{.Id}}')
    name="multica-pi-desktop/$service:${id#sha256:}"
    docker tag "$id" "$name"
    names+=("$name")
    echo "$service $name"
done > "$dest/images.txt"
docker save "${names[@]}" | gzip -1 > "$dest/images.tar.gz"
