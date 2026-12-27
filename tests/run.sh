#!/bin/sh
# Everything that can be checked without the live server: sh tests/run.sh
set -eu
cd "$(dirname "$0")/.."

docker build -q --build-arg PROGRAM=nothing --build-arg WEB=nothing -t dota-coach:test . >/dev/null
failed=
for file in tests/*.py; do
    case $file in tests/episode.py) continue ;; esac # needs a running server and a browser
    if docker run --rm -e HOST_IP=127.0.0.1 -e HOST_PORT=8765 -v "$PWD/tests:/app/tests:ro" dota-coach:test \
        python -B "$file" >/tmp/dota-coach-test.log 2>&1; then
        echo "OK   $file"
    else
        echo "FAIL $file"
        tail -15 /tmp/dota-coach-test.log
        failed=1
    fi
done
for file in tests/*.ts; do
    if bun "$file" >/tmp/dota-coach-test.log 2>&1; then
        echo "OK   $file"
    else
        echo "FAIL $file"
        tail -15 /tmp/dota-coach-test.log
        failed=1
    fi
done
npm run --silent --prefix web check && echo "OK   web types" || failed=1
[ -z "$failed" ] || exit 1
echo "Всё прошло"
