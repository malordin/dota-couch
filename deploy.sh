#!/bin/sh
# Update the running service without cutting the coach off. Run on the server: sh deploy.sh
set -eu
cd "$(dirname "$0")"

started=$(date +%s)
took() { echo "== $1: $(($(date +%s) - started)) с от начала"; }

# The old containers keep answering while the image builds. Every step is shown with its time.
docker compose build
took "образ собран"

# An instance without /busy (an older version) or one that doesn't answer counts as free.
busy() {
    for service in coach guest; do
        [ -n "$(docker compose ps -q --status running "$service")" ] || continue
        [ "$(docker compose exec -T "$service" python -c 'import urllib.request
try:
    print(urllib.request.urlopen("http://127.0.0.1:8765/busy", timeout=5).read().decode())
except Exception:
    print("no")')" != yes ] || return 0
    done
    [ -z "$(docker compose ps -q --status running friends)" ] ||
        [ "$(docker compose exec -T friends python friends.py busy)" != yes ] || return 0
    return 1
}

# ponytail: a question asked in the seconds between the last check and the restart is still lost
waited=0
while busy; do
    if [ "$waited" -ge 600 ]; then
        echo "Тренер занят дольше 10 минут, не перезапускаю"
        exit 1
    fi
    [ "$waited" -gt 0 ] || echo "Тренер занят, жду..."
    sleep 3
    waited=$((waited + 3))
done

docker compose up -d --wait
took "контейнеры перезапущены и здоровы"

# The disk is shared and both of these only grow. Images: only the ones this app replaced (the label is set in the
# Dockerfile). Build cache: it is one for the whole server, the longest unused goes first. Both limits are needed:
# by default BuildKit keeps a tenth of the disk however low the maximum is.
docker image prune -f --filter label=app=dota-coach >/dev/null || echo "Старые образы не убраны"
docker builder prune -af --reserved-space 5gb --max-used-space 10gb >/dev/null || echo "Кэш сборки не убран"
took "убраны старые образы и лишний кэш"
