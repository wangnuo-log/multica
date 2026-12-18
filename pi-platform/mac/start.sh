#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
export PATH="/Applications/Docker.app/Contents/Resources/bin:/usr/local/bin:/usr/bin:/bin"
export DOCKER_CONTEXT=desktop-linux
unset DOCKER_HOST COMPOSE_PROFILES
exec 3<&0 </dev/null
site=$1
port=$2
mkdir -p "$site"
export SITE_SCRIPTS="$site/desktop-$(shasum -a 256 setup.py chat_archive.py | shasum -a 256 | cut -c1-16)"
mkdir -p "$SITE_SCRIPTS"
for file in setup.py chat_archive.py; do
    if ! cmp -s "$file" "$SITE_SCRIPTS/$file"; then
        cp "$file" "$SITE_SCRIPTS/$file.new"
        mv "$SITE_SCRIPTS/$file.new" "$SITE_SCRIPTS/$file"
    fi
done
if ! docker info >/dev/null 2>&1; then
    open -gj -a Docker
    for i in {1..120}; do
        docker info >/dev/null 2>&1 && break
        sleep 2
    done
    docker info >/dev/null
fi
docker compose version >/dev/null
inspect_images() {
    while read -r service image; do
        [[ $(docker image inspect "$image" -f '{{.Id}}' 2>/dev/null) == sha256:"${image##*:}" ]] || return 1
    done < images.txt
}
if ! inspect_images; then
    docker load -i images.tar.gz
    inspect_images
fi
while read -r service image; do
    export "IMAGE_${service//-/_}=$image"
done < images.txt
export SITE_DATA="$site/data" TLS_DIR="$site/tls" SITE_PORT="$port" SITE_URL="https://127.0.0.1:$port"
mkdir -p "$SITE_DATA"/{finance,knowledge,task-archive,chat-archive}
if [[ ! -f "$site/site.env" ]]; then
    [[ ! -e "$site/workspace" ]] || exit 12
    password=$(openssl rand -hex 32)
    cat > "$site/site.new" <<ENV
POSTGRES_DB=multica
POSTGRES_USER=multica
POSTGRES_PASSWORD=$password
DATABASE_URL=postgres://multica:$password@postgres:5432/multica?sslmode=disable
JWT_SECRET=$(openssl rand -hex 48)
ENV
    mv "$site/site.new" "$site/site.env"
fi
if [[ -d "$TLS_DIR" ]] && ! openssl x509 -checkend 604800 -noout -in "$TLS_DIR/server.crt"; then
    mv "$TLS_DIR" "$site/tls-$(uuidgen)"
fi
if [[ ! -d "$TLS_DIR" ]]; then
    tmp=$(mktemp -d "$site/tls.XXXXXX")
    printf '[req]\ndistinguished_name=dn\nx509_extensions=ext\n[dn]\n[ext]\nsubjectAltName=IP:127.0.0.1,DNS:localhost\nextendedKeyUsage=serverAuth\n' > "$tmp/cert.cnf"
    openssl req -x509 -newkey rsa:2048 -nodes -days 365 -sha256 -subj /CN=localhost -config "$tmp/cert.cnf" -out "$tmp/server.crt" -keyout "$tmp/server.key"
    openssl x509 -in "$tmp/server.crt" -outform der -out "$tmp/server.der"
    mv "$tmp" "$TLS_DIR"
fi
if [[ ! -f "$site/project" ]]; then
    [[ ! -e "$site/workspace" ]] || exit 12
    uuidgen | tr 'A-Z' 'a-z' > "$site/project"
fi
project="multica-pi-$(cat "$site/project")"
compose() {
    docker compose -p "$project" --env-file "$site/site.env" -f compose.json "$@"
}
export WORKSPACE=""
if [[ ! -s "$site/workspace" ]]; then
    compose up -d postgres backend
    compose run --rm --no-deps -T setup <&3 > "$site/workspace.new"
    grep -Eq '^[0-9a-f-]{36}$' "$site/workspace.new"
    mv "$site/workspace.new" "$site/workspace"
else
    docker volume inspect "${project}_pgdata" "${project}_backend_uploads" >/dev/null || exit 12
fi
WORKSPACE=$(cat "$site/workspace")
compose up -d
if [[ -n "${tmp:-}" ]]; then compose restart gateway; fi
for i in {1..90}; do
    if curl --noproxy '*' -fsS --max-time 4 --cacert "$TLS_DIR/server.crt" "$SITE_URL/login" >/dev/null; then exit 0; fi
    sleep 1
done
exit 13
