# PostgreSQL graph shared-schema staging PoC

This PoC tests Cognee `GRAPH_DATABASE_PROVIDER=postgres_demo` with
`GRAPH_DATASET_DATABASE_HANDLER=postgres_graph_shared`. It uses fake data in a
separate Docker-in-Docker daemon. Both Cognee APIs run as image user `cognee`,
with no Docker socket mount. It does not change the production Compose stack
or install global MCP/plugin configuration. The upstream graph adapter says
it is a demo and not production-ready. The current Compose file builds a
project-local [hardening image](./Dockerfile.hardening) from the pinned upstream
image; [`patch.py`](./hardening/patch.py) refuses an unexpected source hash.
`.dockerignore` excludes `.env` and backup archives from the image build context.

From the repository root:

```sh
bash poc/postgres-graph/init.sh
docker run -d --rm --privileged --name mcom-pggraph-poc-dind \
  -v "$PWD/poc/postgres-graph:/poc:ro" -v "$PWD/poc/rbac:/smoke:ro" docker:27-dind
docker exec -w /poc mcom-pggraph-poc-dind docker compose --progress quiet build cognee-1
docker exec -w /poc mcom-pggraph-poc-dind docker compose --progress quiet up -d ollama
docker exec mcom-pggraph-poc-dind sh /poc/pull-model.sh
docker exec -w /poc mcom-pggraph-poc-dind docker compose --progress quiet up -d
docker exec mcom-pggraph-poc-dind docker cp /smoke/llm-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/llm-smoke.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 python /tmp/llm-smoke.py
docker exec mcom-pggraph-poc-dind docker cp /smoke/llm-acl-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/llm-acl-smoke.py
docker exec mcom-pggraph-poc-dind docker exec -e RBAC_RESTORE_FIXTURE_OUT=/tmp/rbac-restore-fixture.json \
  mcom-pggraph-poc-cognee-1-1 python /tmp/llm-acl-smoke.py
docker exec mcom-pggraph-poc-dind docker cp /poc/graph-context-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/graph-context-smoke.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 \
  python /tmp/graph-context-smoke.py /tmp/rbac-restore-fixture.json
docker exec mcom-pggraph-poc-dind docker cp /poc/concurrent-remember-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/concurrent-remember-smoke.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 \
  python /tmp/concurrent-remember-smoke.py /tmp/rbac-restore-fixture.json
docker exec mcom-pggraph-poc-dind sh /poc/run-failover.sh
```

The ACL script writes a fixture containing test passwords inside API 1 at
`/tmp/rbac-restore-fixture.json`; it is outside Git. It only creates that file
when `RBAC_RESTORE_FIXTURE_OUT` is set and the path does not exist. To recheck
the initial ACL after other probes, copy `/smoke/verify-restore.py` into API 1
and run it with that fixture. Check host free space before additional data,
backup or restore; the [current gate](../../memory-bank/phase-1-backend-survey.md)
reserves at least 50 GiB after each heavy step.

When all tests and evidence are complete, stop the throwaway daemon with
`docker stop mcom-pggraph-poc-dind`; its `--rm` container removes its temporary
daemon and volumes. Remove `poc/postgres-graph/.env` after the final check.

## Cold backup and restore gate

The [bundle script](./backup-bundle.py) is for this disposable PoC only. Run
`backup` while both APIs and Postgres are up. It captures the private ACL
fixture and ten dataset mappings, stops the Compose services, then archives
Postgres and Cognee storage. Ollama model files are a replaceable cache.

```sh
python3 poc/postgres-graph/backup-bundle.py backup poc/postgres-graph/backups/pggraph-10-datasets.tar.gz
python3 poc/postgres-graph/backup-bundle.py inspect poc/postgres-graph/backups/pggraph-10-datasets.tar.gz
docker stop mcom-pggraph-poc-dind
docker run -d --rm --privileged --name mcom-pggraph-poc-dind \
  -v "$PWD/poc/postgres-graph:/poc:ro" -v "$PWD/poc/rbac:/smoke:ro" docker:27-dind
python3 poc/postgres-graph/backup-bundle.py preflight poc/postgres-graph/backups/pggraph-10-datasets.tar.gz
python3 poc/postgres-graph/backup-bundle.py restore poc/postgres-graph/backups/pggraph-10-datasets.tar.gz
docker exec -w /poc mcom-pggraph-poc-dind docker compose --progress quiet build cognee-1
docker exec -w /poc mcom-pggraph-poc-dind docker compose --progress quiet up -d ollama
docker exec mcom-pggraph-poc-dind sh /poc/pull-model.sh
docker exec -w /poc mcom-pggraph-poc-dind docker compose --progress quiet up -d
python3 poc/postgres-graph/backup-bundle.py verify-metadata poc/postgres-graph/backups/pggraph-10-datasets.tar.gz
python3 poc/postgres-graph/backup-bundle.py install-fixture poc/postgres-graph/backups/pggraph-10-datasets.tar.gz
docker exec mcom-pggraph-poc-dind docker cp /smoke/verify-restore.py mcom-pggraph-poc-cognee-1-1:/tmp/verify-restore.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 \
  python /tmp/verify-restore.py /tmp/rbac-restore-fixture.json --post-restore-write
docker exec mcom-pggraph-poc-dind docker cp /poc/graph-context-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/graph-context-smoke.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 \
  python /tmp/graph-context-smoke.py /tmp/rbac-restore-fixture.json
```

For another machine, copy the archive privately, extract `poc.env` to
`poc/postgres-graph/.env` with mode `0600`, then run preflight and restore on a
**fresh** DIND daemon. The archive contains test passwords and a JWT signing
secret. Preflight checks archive members and SHA256, `.env`, empty target
volumes/containers, ports and `50 GiB + expanded volume size + archive size`
of free host space before creating a volume. Keep the archive outside Git.
The [capacity and restore result](../../memory-bank/phase-1-pggraph-capacity-restore.md)
records the tested behavior and its limits.

## Hardening probes

The [staging result](../../memory-bank/phase-1-pggraph-hardening.md) records the
exact measurements and remaining production blockers. With ten fake datasets
(eight filler datasets from `RBAC_ACL_FILLER_DATASETS=8` plus shared/private),
the following probes exercise the migration, UI guard, graph lock and database
failure. `check-patch.py` deliberately drops provenance columns on **one empty
filler schema**; do not point it at a dataset containing memory.

```sh
docker exec mcom-pggraph-poc-dind docker cp /poc/hardening/check-patch.py mcom-pggraph-poc-cognee-1-1:/tmp/check-patch.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 \
  python /tmp/check-patch.py FILLER_DATASET_UUID
python3 poc/postgres-graph/hardening/run-graph-load.py
python3 poc/postgres-graph/hardening/run-fault-injection.py
```

The fault script kills and restarts only the isolated PoC Postgres container,
then retries one `remember`. It prints the marker for the follow-up check:

```sh
docker exec mcom-pggraph-poc-dind docker cp /poc/hardening/check-fault.py mcom-pggraph-poc-cognee-2-1:/tmp/check-fault.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-2-1 \
  python /tmp/check-fault.py SHARED_DATASET_UUID PRINTED_MARKER
```

After injecting 2,001 fake nodes into an empty filler schema, run
`check-ui-http.py FILLER_DATASET_UUID SHARED_DATASET_UUID` inside API 2 to
confirm HTTP 413 on both APIs. Keep this graph-size probe last; it intentionally
adds synthetic nodes without vector entries. The hardening image and scripts
are staging artifacts, not a production deployment recipe.
