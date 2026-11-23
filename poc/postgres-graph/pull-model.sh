#!/bin/sh
set -eu

container=mcom-pggraph-poc-ollama-1
model_manifest=/root/.ollama/models/manifests/registry.ollama.ai/library/llama3.2/3b
expected=a52a4a87c5affc63e344f4974f75bcc5b478b40e641df57d0f40941dfc406c94

docker exec "$container" ollama pull llama3.2:3b
actual=$(docker exec "$container" sha256sum "$model_manifest" | cut -d ' ' -f 1)
if [ "$actual" != "$expected" ]; then
  echo "Model manifest digest changed: $actual (expected $expected)" >&2
  exit 1
fi
echo "Verified llama3.2:3b model manifest SHA256: $actual"

if [ "${1:-}" = "--upgrade" ]; then
  embedding_manifest=/root/.ollama/models/manifests/registry.ollama.ai/library/all-minilm/22m
  expected_embedding=692629b6278dbb5874038a004782bf661d23d1fae05c1c551a3d70dc2e2fe092
  docker exec "$container" ollama pull all-minilm:22m
  actual_embedding=$(docker exec "$container" sha256sum "$embedding_manifest" | cut -d ' ' -f 1)
  if [ "$actual_embedding" != "$expected_embedding" ]; then
    echo "Embedding model manifest digest changed: $actual_embedding" >&2
    exit 1
  fi
  echo "Verified all-minilm:22m model manifest SHA256: $actual_embedding"
fi
