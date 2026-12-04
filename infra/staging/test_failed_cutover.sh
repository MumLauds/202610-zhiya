#!/usr/bin/env bash
# Exercise the host release entry point against a fresh project on the local Docker engine.
set -euo pipefail
[[ $# == 4 ]] || { echo "Expected baseline API/web and candidate API/web image IDs" >&2; exit 2; }
for image in "$@"; do [[ $image =~ ^sha256:[0-9a-f]{64}$ ]]; done
[[ ${DOCKER_HOST:-$(docker context inspect -f '{{.Endpoints.docker.Host}}')} == unix://* ]]
baseline_api=$1 baseline_web=$2
repo_root=$(git rev-parse --show-toplevel)
rejected_sha=$(git rev-parse HEAD)
previous_sha=$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$baseline_api")
[[ $previous_sha =~ ^[0-9a-f]{40}$ && $previous_sha != "$rejected_sha" ]]
drill=$(mktemp -d)
export DEPLOY_DIR="$drill" COMPOSE_PROJECT_NAME="zhiya-drill-$(basename "$drill" | tr '[:upper:].' '[:lower:]-')"
export ZHIYA_PROVIDER_ENV_FILE="$drill/provider.fixture" ZHIYA_DOMAIN=localhost ZHIYA_GATEWAY_PORT=443
export DRILL_PORT=$(python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')
export ZHIYA_API_IMAGE="$baseline_api" ZHIYA_WEB_IMAGE="$baseline_web"
compose=(docker compose --env-file /dev/null -p "$COMPOSE_PROJECT_NAME" -f "$drill/compose.yaml")
close_drill() {
    "${compose[@]}" down --volumes >/dev/null 2>&1 || true
    for tag in api-parent web-parent api web; do
        docker image rm "$COMPOSE_PROJECT_NAME-$tag" >/dev/null 2>&1 || true
    done
    rm -rf -- "$drill"
}
trap close_drill EXIT
mkdir -p "$drill/public" "$drill/releases/$rejected_sha" "$drill/build"
cp "$repo_root"/infra/hk/{deploy.sh,backup.py,receipt.py,release-storage.py} "$drill/"
cp "$repo_root/infra/staging/cutover-drill.yaml" "$drill/compose.yaml"
printf 'isolated fixture\n' > "$ZHIYA_PROVIDER_ENV_FILE"
printf 'services:\n  web:\n    volumes:\n      - ./public:/srv/www/_deployment:ro\n' > "$drill/receipt.yaml"
# Only the remote authorization decision and remote Git ref are supplied locally.
printf 'print("2-1")\n' > "$drill/gate.py"
git() {
    [[ $# == 4 && $1 == ls-remote && $2 == --exit-code && $4 == refs/heads/main ]] || return 2
    printf '%s\trefs/heads/main\n' "$rejected_sha"
}
cat > "$drill/Caddyfile" <<'CADDY'
https://localhost {
    tls internal
    root * /srv/www
    @rejected {
        path /index.html
        file /synthetic-cutover-fault
    }
    route {
        respond @rejected "Candidate failed the local acceptance probe" 503
        handle /api/* {
            reverse_proxy backend:8000 {
                header_down Cache-Control "private, no-store"
            }
        }
        file_server
    }
}
CADDY
docker tag "$3" "$COMPOSE_PROJECT_NAME-api-parent"
docker tag "$4" "$COMPOSE_PROJECT_NAME-web-parent"
touch "$drill/build/fault"
for kind in api web; do
    printf 'FROM %s\n' "$COMPOSE_PROJECT_NAME-$kind-parent" > "$drill/build/Dockerfile"
    if [[ $kind == web ]]; then echo 'COPY fault /srv/www/synthetic-cutover-fault' >> "$drill/build/Dockerfile"; fi
    docker build --quiet --pull=false --label "org.opencontainers.image.revision=$rejected_sha" \
        -t "$COMPOSE_PROJECT_NAME-$kind" "$drill/build" >/dev/null
done
candidate_api=$(docker image inspect -f '{{.Id}}' "$COMPOSE_PROJECT_NAME-api")
candidate_web=$(docker image inspect -f '{{.Id}}' "$COMPOSE_PROJECT_NAME-web")
printf '%s\n' "$candidate_api" "$candidate_web" > "$drill/releases/$rejected_sha/images"
jq -n --arg revision "$previous_sha" --arg backend "$baseline_api" --arg web "$baseline_web" \
   '{ $revision, $backend, $web, run:"1-1" }' > "$drill/last-success.json"
"${compose[@]}" up -d --wait --wait-timeout 120 --no-build --pull never
origin="https://localhost:$DRILL_PORT"
export CURL_CA_BUNDLE="$drill/ca.crt"
for attempt in $(seq 1 30); do
    if "${compose[@]}" cp web:/data/caddy/pki/authorities/local/root.crt "$CURL_CA_BUNDLE" 2>/dev/null; then break; fi
    sleep 1
done
test -s "$CURL_CA_BUNDLE"
family_write() {
    PYTHONPATH="$repo_root/infra/staging" python - "$origin" "$CURL_CA_BUNDLE" "$drill" "$1" <<'PY'
from pathlib import Path
import sys
from smoke_ci import Reader
origin, ca, root, when = sys.argv[1:]
root = Path(root)
family = Reader(origin, ca, "synthetic-cutover-family", register=(when == "before"))
if when == "after":
    expected = [int((root / phase).read_text()) for phase in ("before", "during")]
    actual = [p["childProfileId"] for p in family.request("/child-profiles")["items"]]
    assert len(set(expected)) == 2 and actual == expected
    assert family.create_profile() not in expected
else:
    (root / when).write_text(str(family.create_profile()))
PY
}
curl() {
    # The application is already serving on the candidate images when its real HTTPS probe arrives.
    if [[ " $* " == *" https://localhost/index.html "* ]]; then
        [[ $(docker inspect -f '{{.Image}}' "$COMPOSE_PROJECT_NAME-backend-1") == "$candidate_api" ]] || return 1
        [[ $(docker inspect -f '{{.Image}}' "$COMPOSE_PROJECT_NAME-web-1") == "$candidate_web" ]] || return 1
        [[ $(edition_counts) == "$counts" && -z $(edition_sql 'PRAGMA foreign_key_check') ]] || return 1
        [[ $(edition_sql "SELECT strict FROM pragma_table_list WHERE name='library_edition_reviews'") == 1 ]] || return 1
        edition_sql "INSERT INTO library_edition_reviews(version_id,quality_grade) VALUES(87,'B')" || return 1
        family_write during || return 1
        command curl --silent --show-error -o /dev/null -w '%{http_code}' "$origin/index.html" > "$drill/candidate-status"
    fi
    command curl --connect-to "localhost:443:127.0.0.1:$DRILL_PORT" "$@"
}
# This volume belongs to the disposable drill. The previous release initializes its original schema.
edition_sql() {
    command docker exec "$COMPOSE_PROJECT_NAME-backend-1" python -c '
import os, sqlite3, sys
with sqlite3.connect("file:" + os.environ["ZHIYA_DB_PATH"] + "?mode=rw", uri=True) as db:
    db.execute("PRAGMA foreign_keys=ON")
    for row in db.execute(sys.argv[1]):
        print(*row, sep="|")
' "$1"
}
edition_counts() {
    edition_sql 'SELECT (SELECT count(*) FROM story_versions), (SELECT count(*) FROM story_pages),
                        (SELECT count(*) FROM reading_sessions), (SELECT count(*) FROM reading_reports)'
}
family_write before
[[ -z $(edition_sql "SELECT name FROM sqlite_schema WHERE name='library_edition_reviews'") ]]
command docker exec -i "$COMPOSE_PROJECT_NAME-backend-1" python -c '
import os, sqlite3, sys
with sqlite3.connect("file:" + os.environ["ZHIYA_DB_PATH"] + "?mode=rw", uri=True) as db:
    db.executescript("PRAGMA foreign_keys=ON; BEGIN IMMEDIATE;\n" + sys.stdin.read())
' < "$repo_root/database/tests/fixtures/library_edition_history.sql"
counts=$(edition_counts)
[[ $counts == '1|2|1|1' ]]
# A candidate with a read-only legacy volume must exit during lifespan, before opening its port.
if timeout 45 docker run --rm --network none --volumes-from "$COMPOSE_PROJECT_NAME-backend-1:ro" \
        -e ZHIYA_DB_PATH=/var/lib/zhiya/zhiya.sqlite3 "$candidate_api" > "$drill/readonly.log" 2>&1; then exit 1; fi
grep -Ei 'library_edition_reviews:.*(readonly|read.only)' "$drill/readonly.log" >/dev/null
echo "PASS: read-only legacy container rejected; old fixture counts (versions|pages|sessions|reports): $counts"
db_identity() { docker exec "$COMPOSE_PROJECT_NAME-backend-1" stat -c '%d:%i' /var/lib/zhiya/zhiya.sqlite3; }
original_db=$(db_identity)
started=$SECONDS
set +e
(source "$drill/deploy.sh")
failed=$?
set -e
[[ $failed != 0 && $(cat "$drill/candidate-status") == 503 && -s $drill/during ]]
[[ ! -e $drill/pending && ! -e $drill/history-hold && ! -e $drill/public/current.json ]]
[[ $(docker inspect -f '{{.Image}}' "$COMPOSE_PROJECT_NAME-backend-1") == "$baseline_api" ]]
[[ $(docker inspect -f '{{.Image}}' "$COMPOSE_PROJECT_NAME-web-1") == "$baseline_web" ]]
[[ $(db_identity) == "$original_db" ]]
backup=$(head -n 1 "$drill/releases/$rejected_sha/attempt-2-1")
docker exec "$COMPOSE_PROJECT_NAME-backend-1" python -c \
    'import sqlite3,sys; db=sqlite3.connect("file:"+sys.argv[1]+"?mode=ro",uri=True); assert db.execute("select id from child_profiles").fetchall()==[(int(sys.argv[2]),)]' \
    "$backup" "$(cat "$drill/before")"
family_write after
[[ $(edition_counts) == "$counts" && $(edition_sql 'SELECT version_id,quality_grade FROM library_edition_reviews') == '87|B' ]]
echo "PASS: legacy container migrated; four business counts preserved ($counts); previous images retained the new review"
command curl --silent --show-error --fail "$origin/api/v1/health" | jq -e '.data.status == "ok"' >/dev/null
command curl --silent --show-error --fail "$origin/" | cmp - <(docker exec "$COMPOSE_PROJECT_NAME-web-1" cat /srv/www/index.html)
(source "$drill/deploy.sh")
cmp "$drill/last-success.json" "$drill/public/current.json"
echo "PASS: rejected candidate HTTP 503; original backend, web and SQLite identity restored; baseline and post-switch writes readable; old HTTPS service accepts a new write ($((SECONDS-started)) s)."
if [[ -n ${CUTOVER_EVIDENCE_DIR:-} ]]; then
    mkdir -p "$CUTOVER_EVIDENCE_DIR"
    jq -n --arg baseline "$previous_sha" --arg candidate "$rejected_sha" --argjson elapsed "$((SECONDS-started))" \
        '{baseline:$baseline, candidate:$candidate, candidateHttp:503, originalImagesAndFile:true, backupProfiles:1, restoredProfiles:2, writableAfterRollback:true, seconds:$elapsed}' \
        > "$CUTOVER_EVIDENCE_DIR/cutover.json"
    # Trust only the ephemeral loopback leaf public key in this disposable Chrome profile.
    spki=$(openssl s_client -connect "127.0.0.1:$DRILL_PORT" -servername localhost </dev/null 2>/dev/null |
        openssl x509 -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | openssl base64 -A)
    google-chrome --headless --no-sandbox --disable-gpu --disable-dev-shm-usage --no-first-run \
        --user-data-dir="$drill/chrome" --ignore-certificate-errors-spki-list="$spki" --window-size=1280,800 \
        --virtual-time-budget=3000 --screenshot="$CUTOVER_EVIDENCE_DIR/restored-home.png" "$origin/" >/dev/null
    test -s "$CUTOVER_EVIDENCE_DIR/restored-home.png"
fi

# An incompatible legacy definition must fail during real candidate startup. Restore the
# previous images via deploy.sh's EXIT trap and verify the receipt, the volume and its rows.
edition_sql 'ALTER TABLE library_edition_reviews ADD COLUMN legacy_note TEXT'
printf 'print("3-1")\n' > "$drill/gate.py"
docker() {
    local rc=0
    command docker "$@" || rc=$?
    if (( rc != 0 )) && [[ $1 == compose ]]; then
        command docker logs "$COMPOSE_PROJECT_NAME-backend-1" > "$drill/startup-error" 2>&1 || true
    fi
    return "$rc"
}
set +e
(source "$drill/deploy.sh")
failed=$?
set -e
unset -f docker
[[ $failed != 0 && -s "$drill/startup-error" ]]
grep -F 'library_edition_reviews: incompatible' "$drill/startup-error" >/dev/null
[[ ! -e $drill/pending && ! -e $drill/history-hold && ! -e $drill/public/current.json ]]
[[ $(docker inspect -f '{{.Image}}' "$COMPOSE_PROJECT_NAME-backend-1") == "$baseline_api" ]]
[[ $(docker inspect -f '{{.Image}}' "$COMPOSE_PROJECT_NAME-web-1") == "$baseline_web" ]]
[[ $(db_identity) == "$original_db" && $(edition_counts) == "$counts" ]]
[[ $(edition_sql 'SELECT version_id,quality_grade FROM library_edition_reviews') == '87|B' ]]
[[ $(edition_sql "SELECT count(*) FROM pragma_table_info('library_edition_reviews') WHERE name='legacy_note'") == 1 ]]
[[ -z $(edition_sql 'PRAGMA foreign_key_check') ]]
backup=$(head -n 1 "$drill/releases/$rejected_sha/attempt-3-1")
docker exec -i "$COMPOSE_PROJECT_NAME-backend-1" python - verify "$backup" < "$drill/backup.py"
command curl --silent --show-error --fail "$origin/api/v1/health" | jq -e '.data.status == "ok"' >/dev/null
(source "$drill/deploy.sh")
cmp "$drill/last-success.json" "$drill/public/current.json"
echo "PASS: migration failure restored the previous healthy images and receipt; SQLite identity, review and counts ($counts) retained; backup and foreign keys verified"
