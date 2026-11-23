#!/bin/sh
set -eu

api1=mcom-pggraph-poc-cognee-1-1
api2=mcom-pggraph-poc-cognee-2-1
project=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' "$api1")
if [ "$project" != mcom-pggraph-poc ]; then
  echo "Refusing to stop API 1 outside isolated PoC: $project" >&2
  exit 1
fi

docker cp /poc/failover-http-smoke.py "$api2":/tmp/failover-http-smoke.py
docker exec "$api2" python /tmp/failover-http-smoke.py prepare
docker stop "$api1" >/dev/null
trap 'docker start "$api1" >/dev/null' EXIT HUP INT TERM
docker exec "$api2" python /tmp/failover-http-smoke.py down
docker start "$api1" >/dev/null
docker exec "$api2" python /tmp/failover-http-smoke.py after
trap - EXIT HUP INT TERM
