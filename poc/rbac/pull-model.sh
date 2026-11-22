#!/bin/sh
# Run inside the isolated Docker-in-Docker daemon after `compose up -d ollama`.
set -eu

container=mcom-rbac-poc-ollama-1
model_manifest=/root/.ollama/models/manifests/registry.ollama.ai/library/llama3.2/3b
expected=a52a4a87c5affc63e344f4974f75bcc5b478b40e641df57d0f40941dfc406c94

docker exec "$container" ollama pull llama3.2:3b
actual=$(docker exec "$container" sha256sum "$model_manifest" | cut -d ' ' -f 1)
if [ "$actual" != "$expected" ]; then
  echo "Model manifest digest changed: $actual (expected $expected)" >&2
  exit 1
fi
echo "Verified llama3.2:3b model manifest SHA256: $actual"
