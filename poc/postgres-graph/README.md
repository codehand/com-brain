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

## Phase 2 identity and role smoke

On a disposable staging daemon with both APIs healthy, run the
[identity smoke](./hardening/phase2-identity-smoke.py) inside API 1. It creates
fake users, a team tenant, roles, datasets and an API key in staging. It checks
active tenant, tenant capabilities, role ACL, share/revoke, delete and API key
revocation through both APIs. It restores the original active tenant of the
default user after the run, including when an assertion fails.

```sh
docker exec mcom-pggraph-poc-dind docker cp \
  /poc/hardening/phase2-identity-smoke.py \
  mcom-pggraph-poc-cognee-1-1:/tmp/phase2-identity-smoke.py
docker exec mcom-pggraph-poc-dind docker exec \
  mcom-pggraph-poc-cognee-1-1 python /tmp/phase2-identity-smoke.py
```

The [result](../../memory-bank/phase-2-identity-staging.md) covers API
identity and ACL only. Each run leaves fake fixture data in the disposable
daemon; use a fresh daemon for load baselines.

To create the empty `example-backend-server-v1-memory-5dcec5f9` dataset and
three real staging login accounts, use
[`provision-example-staging.py`](./provision-example-staging.py) on a DIND
daemon where `mofy-team` does not already exist. The script writes passwords
to a mode `0600` file inside API 1 and prints only account emails and IDs.
Move that file to a private location outside Git before removing the temporary
copy. It refuses to overwrite an existing credentials file or reuse a tenant.
The current provisioned account details are in the
[staging report](../../memory-bank/phase-2-identity-staging.md).

## Cold backup and restore gate

The [bundle script](./backup-bundle.py) is for this disposable PoC only. Run
`backup` while both APIs and Postgres are up. It captures the private ACL
fixture and ten dataset mappings, stops the Compose services, then archives
Postgres and Cognee storage. When the optional coding proxy key is present in
`.env`, the archive retains only the three base PoC values and excludes that
key. Ollama model files are a replaceable cache.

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

## Upgrade from a historical Cognee image

Use the same disposable Compose stack and start each case with fresh data
volumes. Run the commands below in Bash from the repository root. The overrides
pin official source images and preserve the embedding model across the upgrade.

| Source | Graph layout | `source_image` | `layout_flags` | `backup_flags` |
| --- | --- | --- | --- | --- |
| Cognee 1.2.2 | One database per dataset, before provenance | `compose.cognee-1.2.2.yaml` | `(-f hardening/compose.legacy-graph.yaml)` | `(--legacy-graph)` |
| Cognee 1.5.3 | Shared database, one schema per dataset, with provenance | `compose.cognee-1.5.3.yaml` | `()` | `(--dataset-count 2)` |

Set `source_image` and the two Bash arrays from the table. Keep the temporary
archive private because it contains the staging secrets and fixture passwords.
Use the DIND startup command at the top of this README after `init.sh`.

```sh
work=$(mktemp -d)
archive="$work/previous-release.tar.gz"
compose() {
  docker exec -w /poc mcom-pggraph-poc-dind docker compose -f compose.yaml \
    -f hardening/compose.upgrade-embedding.yaml "${layout_flags[@]}" "$@"
}
compose up -d --wait postgres ollama
docker exec mcom-pggraph-poc-dind sh /poc/pull-model.sh --upgrade
compose -f "hardening/$source_image" up -d --no-build --wait
docker exec mcom-pggraph-poc-dind docker cp /smoke/llm-acl-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/llm-acl-smoke.py
docker exec mcom-pggraph-poc-dind docker exec -e RBAC_ACL_UPLOAD_TEXT=1 \
  -e RBAC_RESTORE_FIXTURE_ONLY=1 -e RBAC_RESTORE_FIXTURE_OUT=/tmp/rbac-restore-fixture.json \
  mcom-pggraph-poc-cognee-1-1 python /tmp/llm-acl-smoke.py
python3 poc/postgres-graph/hardening/snapshot-restored-graph.py > "$work/before.json"
python3 poc/postgres-graph/backup-bundle.py backup "$archive" "${backup_flags[@]}"
python3 poc/postgres-graph/backup-bundle.py inspect "$archive"
```

Stop the source DIND daemon and start a fresh one with the same bind mounts and
staging `.env`. Run these commands before starting either target API:

```sh
python3 poc/postgres-graph/backup-bundle.py restore "$archive"
compose build cognee-1
compose up -d --wait postgres
python3 poc/postgres-graph/backup-bundle.py verify-metadata "$archive"
python3 poc/postgres-graph/hardening/snapshot-restored-graph.py > "$work/restored.json"
cmp "$work/before.json" "$work/restored.json"
```

For the 1.2.2 case, set ownership of the restored Cognee volume to the target
image user, then upgrade first to the provenance revision and compare state.
The source image ran as root. Both cases then upgrade to `head`.

```sh
run_migrations() {
  compose run --rm --no-deps -T \
    -v /poc/hardening/migration-runner-client.py:/tmp/runner.py:ro \
    --entrypoint python cognee-1 /tmp/runner.py "$1"
}
if [ "$source_image" = compose.cognee-1.2.2.yaml ]; then
  compose run --rm --no-deps -T --user 0 --entrypoint sh cognee-1 \
    -c 'chown -R cognee:cognee /cognee-storage'
  run_migrations postgres_graph_provenance_columns
  python3 poc/postgres-graph/hardening/snapshot-restored-graph.py > "$work/provenance.json"
fi
run_migrations head
python3 poc/postgres-graph/hardening/snapshot-restored-graph.py \
  --after-upgrade "$work/before.json" > "$work/after.json"
compose up -d --wait ollama
docker exec mcom-pggraph-poc-dind sh /poc/pull-model.sh --upgrade
compose up -d --no-build --wait
python3 poc/postgres-graph/backup-bundle.py install-fixture "$archive"
```

Run the `verify-restore.py --post-restore-write` and `graph-context-smoke.py`
commands from the cold backup section. Add `--legacy-graph` only to
`graph-context-smoke.py` for the 1.2.2 case. Stop DIND and remove the private
archive, scratch directory and staging `.env` after collecting results.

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

Run the [populated migration rehearsal](../../memory-bank/phase-1-pggraph-migration-runner.md)
only on a fresh, disposable DIND staging daemon after `llm-acl-smoke.py` has
created the shared/private datasets. It drops eight provenance columns from
the populated shared graph, moves its revision back one step, injects a DDL
timeout, and retries through the real runner. It is destructive to the staging
schema and is not a production migration command. After it succeeds, verify
both APIs and a new write using the private fixture inside API 1:

```sh
python3 poc/postgres-graph/hardening/rehearse-migration.py
docker exec mcom-pggraph-poc-dind docker cp /smoke/verify-restore.py mcom-pggraph-poc-cognee-1-1:/tmp/verify-restore.py
docker exec mcom-pggraph-poc-dind docker cp /poc/graph-context-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/graph-context-smoke.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 \
  python /tmp/verify-restore.py /tmp/rbac-restore-fixture.json --post-restore-write
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 \
  python /tmp/graph-context-smoke.py /tmp/rbac-restore-fixture.json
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

## API load test

Use a fresh disposable daemon and the default hardening image and models from
the top of this README. After starting Postgres and Ollama and pulling the model,
start the APIs with the queue wait probe. Then seed the two datasets and check
capacity before the run.

```sh
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.api-load.yaml up -d --no-build --wait
docker exec mcom-pggraph-poc-dind docker cp /smoke/llm-acl-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/llm-acl-smoke.py
docker exec mcom-pggraph-poc-dind docker exec -e RBAC_RESTORE_FIXTURE_ONLY=1 \
  -e RBAC_RESTORE_FIXTURE_OUT=/tmp/rbac-restore-fixture.json \
  mcom-pggraph-poc-cognee-1-1 python /tmp/llm-acl-smoke.py
docker exec mcom-pggraph-poc-dind docker cp /poc/hardening/api-load.py mcom-pggraph-poc-cognee-1-1:/tmp/api-load.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 python /tmp/api-load.py prepare
python3 poc/postgres-graph/measure-capacity.py before-api-load
work=$(mktemp -d)
python3 poc/postgres-graph/hardening/run-api-load.py "$work"
python3 poc/postgres-graph/measure-capacity.py after-api-load
```

The matrix runs 2, 5 and 10 distinct users on both APIs, with one shared dataset
and then with traffic split across two datasets. A final 180 second phase keeps
10 users active and allows in-flight requests to finish. The report separates
foreground writes, CHUNKS, graph context and expected ACL denials. Check the
verdict for each phase and the final data verifier. The command exits with a
failure if any phase misses its gate or stored writes differ from the writes
acknowledged by the API. The pool probe
records client queue waits of at least 1 ms. PostgreSQL connection and lock
counts are sampled during each phase. See the measured results and limits in
the [API load report](../../memory-bank/phase-1-pggraph-api-load.md).

The runner keeps tokens and passwords inside staging. Stop the daemon and
remove the scratch directory and staging `.env` after collecting the results.

## JWT session and timeout replay

After preparing the API load fixture on fresh staging, verify password rotation
and then run the three 10-user phases. Run the timeout probe after the matrix.
It creates another dataset for the replay check.

```sh
docker exec mcom-pggraph-poc-dind docker cp /poc/hardening/jwt-session-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/jwt-session-smoke.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 python /tmp/jwt-session-smoke.py
work=$(mktemp -d)
python3 poc/postgres-graph/hardening/run-api-load.py "$work" --users 10
docker exec mcom-pggraph-poc-dind docker cp /poc/hardening/remember-timeout-smoke.py mcom-pggraph-poc-cognee-1-1:/tmp/remember-timeout-smoke.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 python /tmp/remember-timeout-smoke.py
```

On a write timeout, keep the request ID, exact text and dataset. Poll for
processing completion and recall the request's unique marker. Use the existing
item once confirmed. Keep an unresolved write pending for reconciliation. The
probe replays the same text after confirmation to check physical item, graph
and chunk identities. Concurrent replays before the first write settles remain
outside this test. [Results](../../memory-bank/phase-1-pggraph-jwt-retry.md)

## Profile same-dataset writes

Use a fresh disposable daemon. Enable the timing image alongside the pool
probe when building and starting the APIs. Use the same seed and prepare
commands from the API load section.

```sh
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.api-load.yaml \
  -f hardening/compose.remember-profile.yaml build cognee-1
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.api-load.yaml \
  -f hardening/compose.remember-profile.yaml up -d --no-build --wait
work=$(mktemp -d)
python3 poc/postgres-graph/hardening/run-api-load.py "$work" --same-dataset-repeats 3
python3 poc/postgres-graph/hardening/report-remember-profile.py "$work"
```

Run the report even if the latency gate fails. It joins the three write
initiators per wave with the timing events held in both API containers. The
build flag enables the probes only in the profiling image. The report counts
overlapping Ollama calls once when calculating elapsed time within a write.
[Results](../../memory-bank/phase-1-pggraph-remember-profile.md)

## Coordinate cognify across APIs

On fresh staging, use the coordination overlay in place of the timing overlay.
It enables the timing probes too. The experiment uses a 750 ms collection
window and one PostgreSQL session lock per dataset for the default indexing
and cognify chain.

```sh
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.api-load.yaml \
  -f hardening/compose.cognify-coordination.yaml build cognee-1
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.api-load.yaml \
  -f hardening/compose.cognify-coordination.yaml up -d --no-build --wait
docker exec mcom-pggraph-poc-dind docker cp /poc/hardening/check-coordinator-lock.py mcom-pggraph-poc-cognee-1-1:/tmp/check-coordinator-lock.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-1-1 python /tmp/check-coordinator-lock.py
```

Use the API load section to seed the two datasets and prepare users. Then run
three repeats. If the load command reports a missed gate, collect the timing
report and inspect the request results before cleanup.

```sh
work=$(mktemp -d)
python3 poc/postgres-graph/hardening/run-api-load.py "$work" --same-dataset-repeats 3
python3 poc/postgres-graph/hardening/report-remember-profile.py "$work" --require-coordination
```

The reporter checks that each successful write has coordinator timings and
that local cognify lock intervals on the two replicas never overlap.
It also supports the 10-user split and sustained phases, checking overlap
within each dataset. Run it before recreating the API containers, where the
server timing events are stored. [Reporter verification](../../memory-bank/phase-1-pggraph-profile-reporter.md)
Add `--verify-write-readiness` to the load command on fresh staging to confirm
each write immediately through graph recall on the other API. Each write in
the phase JSON then records an observed time from submission to confirmation.
[Results](../../memory-bank/phase-1-pggraph-cognify-coordination.md)

## Check coordinator handoff after an interrupted write

Use the coordinated image above on a fresh disposable daemon. Wait for both
APIs and seed the ACL fixture **inside API 2**, where the HTTP clients stay
alive during the test. Run the probe from the host.

```sh
docker exec mcom-pggraph-poc-dind docker cp /smoke/llm-acl-smoke.py mcom-pggraph-poc-cognee-2-1:/tmp/llm-acl-smoke.py
docker exec mcom-pggraph-poc-dind docker exec -e RBAC_RESTORE_FIXTURE_ONLY=1 \
  -e RBAC_RESTORE_FIXTURE_OUT=/tmp/rbac-restore-fixture.json \
  mcom-pggraph-poc-cognee-2-1 python /tmp/llm-acl-smoke.py
work=$(mktemp -d)
python3 poc/postgres-graph/hardening/run-coordinator-faults.py >"$work/handoff.jsonl"
docker exec mcom-pggraph-poc-dind docker cp /smoke/verify-restore.py mcom-pggraph-poc-cognee-2-1:/tmp/verify-restore.py
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-cognee-2-1 \
  python /tmp/verify-restore.py /tmp/rbac-restore-fixture.json
```

The runner tests termination of the PostgreSQL session holding the dataset's
coordinator lock and then a SIGKILL of API 1. Use `--case lock-session` or
`--case api-kill` for one fault. PostgreSQL samples show the lock handoff and
both graph waiters. Temporary triggers record committed graph and vector
mutations. The runner checks the data item, graph chunk and vector chunk IDs
before replaying the reconciled API 1 write through API 2. It exits nonzero
when a check fails. Inspect the JSONL for the individual checks.
[Results](../../memory-bank/phase-1-pggraph-cognify-faults.md)

## Check handoff after a partial write commits

Use a fresh disposable daemon with the coordinated image, PostgreSQL and
Ollama from the steps above. Before starting the APIs, enable PostgreSQL
commit timestamps and use the overlay that labels each API's database sessions.

```sh
docker exec mcom-pggraph-poc-dind docker exec mcom-pggraph-poc-postgres-1 \
  psql -X -v ON_ERROR_STOP=1 -U cognee -d cognee -c "ALTER SYSTEM SET track_commit_timestamp = 'on'"
docker exec mcom-pggraph-poc-dind docker restart mcom-pggraph-poc-postgres-1
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.cognify-coordination.yaml \
  -f hardening/compose.coordinator-fault.yaml up -d --no-build --wait
docker exec mcom-pggraph-poc-dind docker cp /smoke/llm-acl-smoke.py mcom-pggraph-poc-cognee-2-1:/tmp/llm-acl-smoke.py
docker exec mcom-pggraph-poc-dind docker exec -e RBAC_RESTORE_FIXTURE_ONLY=1 \
  -e RBAC_RESTORE_FIXTURE_OUT=/tmp/rbac-restore-fixture.json \
  mcom-pggraph-poc-cognee-2-1 python /tmp/llm-acl-smoke.py
work=$(mktemp -d)
python3 poc/postgres-graph/hardening/run-coordinator-partial-faults.py >"$work/partial-handoff.jsonl"
```

The runner tests both fault modes at two boundaries. It pauses API 1 before
vector writes after a graph node commits, or before writing graph edges after a
vector chunk commits. It confirms the visible rows and the queued API 2 session
before injecting the fault. Audit records identify the replica, transaction
and PostgreSQL commit timestamp. The output includes results before replay
and the original pipeline run statuses. Use `--cut after-graph` or
`--cut after-vector` and `--case lock-session` or `--case api-kill` to run
a subset. The runner also checks that no pipeline run from the case remains
`STARTED`. A missed check returns a nonzero exit even when the data recovers.
[Results](../../memory-bank/phase-1-pggraph-partial-write-faults.md)
[SIGKILL verification on the fenced image](../../memory-bank/phase-1-pggraph-sigkill-verification.md)

## Verify bounded SIGKILL recovery

On a fresh disposable daemon, enable PostgreSQL commit timestamps as in the
partial-write setup, then build the recovery image. The recovery overlay also
sets `client_connection_check_interval=1s`, a 15 second minimum age and a
5 second poll interval. Seed the ACL fixture in API 2 using the commands above.

```sh
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.cognify-coordination.yaml \
  -f hardening/compose.rollback-fencing.yaml -f hardening/compose.sigkill-recovery.yaml \
  -f hardening/compose.coordinator-fault.yaml build cognee-1
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.cognify-coordination.yaml \
  -f hardening/compose.rollback-fencing.yaml -f hardening/compose.sigkill-recovery.yaml \
  -f hardening/compose.coordinator-fault.yaml up -d --no-build --wait
work=$(mktemp -d)
MCOM_PGGRAPH_EXPECTED_IMAGE=mcom-pggraph-sigkill-recovery:1.6.7-local \
  MCOM_PGGRAPH_RECOVERY_WAIT_SECONDS=35 \
  python3 poc/postgres-graph/hardening/run-coordinator-partial-faults.py \
  --case api-kill >"$work/sigkill.jsonl"
MCOM_PGGRAPH_EXPECTED_IMAGE=mcom-pggraph-sigkill-recovery:1.6.7-local \
  MCOM_PGGRAPH_RECOVERY_WAIT_SECONDS=35 \
  python3 poc/postgres-graph/hardening/run-coordinator-partial-faults.py \
  --case lock-session >"$work/lock-control.jsonl"
```

Both logs must show every `outcome` value as `true`, especially
`no_unterminated_runs`. The runner checks graph/vector identity and ACL before
replay, then verifies exact-payload replay preserves IDs. To measure load on
the same image, restart the APIs with `compose.api-load.yaml` in place of
`compose.coordinator-fault.yaml`, seed the ACL fixture in API 1 and run the
commands in [API load test](#api-load-test) with `--users 10`. The load overlay
recreates the API containers, so create a fresh fixture. [Results](../../memory-bank/phase-1-pggraph-sigkill-recovery-fix.md)

### Test the coding proxy Responses route

For isolated staging load and recovery checks, add
`hardening/compose.cpw-responses.yaml` last in the Compose command above (and
add `hardening/compose.api-load.yaml` for load measurements). Build `cognee-1`
with the same overlay list before recreating both APIs. Set `CPW_KEY_HUMAN` in
the ignored `poc/postgres-graph/.env` with mode `0600`; never put the key in a
Compose file or report. The overlay selects `gpt-5.6-sol` through the OpenAI
Responses route at `http://host.docker.internal:18080/openai`. The local
`cpw-host-bridge` must forward port 18080 to `coding-proxy:8080`. The Langfuse
project and provider names are Langfuse configuration; Cognee uses the model,
endpoint and client key directly. This overlay removes the API's Ollama startup
dependency and puts the Ollama service behind its optional `ollama` profile;
the FastEmbed embedding model remains local to Cognee.

The staging adapter sets a 25 second end-to-end deadline per Responses call,
with a 24 second SDK timeout and no hidden HTTP or instructor retries. It
does not inherit Cognee's general 240 second retry floor. To repeat a load
gate, start the APIs with the coordination, rollback fencing, SIGKILL
recovery, API load and coding proxy overlays in that order. Then run
`python3 poc/postgres-graph/hardening/run-cpw-sustained.py <new-private-workdir>`
three times, using a new directory each time. Each invocation creates a new
ACL fixture, exercises 10 users for 180 seconds, and writes a profile,
capacity snapshots and a reconciliation report. Failed `remember` requests
retain their marker, dataset and exact fake payload as `unknown_writes`;
the verifier checks data, graph, vector and recall before classifying one as
completed. It does not replay an unknown write.

The local Postman simulations in `postman/simulations/` exercise a slow
Responses endpoint and HTTP 503 without using a real key. The
`compose.cpw-hang-probe.yaml` overlay and `cpw-hang-api-smoke.py` are only for
the isolated slow-endpoint experiment; remove that overlay before real load
or fault testing.

Keep the SIGKILL recovery, rollback fencing and coordination overlays enabled
while comparing it with the Ollama measurements. Run the ACL/graph smoke, the
10-user sustained phase and fault probes before updating the production gate.

## Check whether a delayed rollback removes recovered data

Follow the partial-write setup above on a fresh disposable daemon. Include
the rollback overlay in the command that starts the APIs, then seed the ACL
fixture inside API 2.

```sh
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.cognify-coordination.yaml \
  -f hardening/compose.coordinator-fault.yaml -f hardening/compose.rollback-fault.yaml \
  up -d --no-build --wait
work=$(mktemp -d)
python3 poc/postgres-graph/hardening/run-coordinator-rollback-fault.py --replay >"$work/delayed-rollback.jsonl"
```

The API 1 worker pauses a marked rollback after it reads the deletion targets
and before it starts a deletion transaction. The runner confirms API 2
committed an update of the same graph chunk and both APIs can read that item.
It then releases API 1 and checks the exact row identities, per-item pipeline
stamps and recall. A failed gate exits nonzero. `--replay` runs one ordinary
exact-payload retry after the failed state has been recorded and both writes
have stopped.
[Results](../../memory-bank/phase-1-pggraph-delayed-rollback.md)

## Verify rollback fencing and the foreground write receipt

Use a fresh disposable daemon and enable commit timestamps as in the partial
write setup. Build and start both APIs with the fenced image and fault probes:

```sh
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.cognify-coordination.yaml \
  -f hardening/compose.rollback-fencing.yaml \
  -f hardening/compose.coordinator-fault.yaml -f hardening/compose.rollback-fault.yaml \
  build cognee-1
docker exec -w /poc mcom-pggraph-poc-dind docker compose \
  -f compose.yaml -f hardening/compose.cognify-coordination.yaml \
  -f hardening/compose.rollback-fencing.yaml \
  -f hardening/compose.coordinator-fault.yaml -f hardening/compose.rollback-fault.yaml \
  up -d --no-build --wait
docker exec mcom-pggraph-poc-dind docker cp /smoke/llm-acl-smoke.py mcom-pggraph-poc-cognee-2-1:/tmp/llm-acl-smoke.py
docker exec mcom-pggraph-poc-dind docker exec -e RBAC_RESTORE_FIXTURE_ONLY=1 \
  -e RBAC_RESTORE_FIXTURE_OUT=/tmp/rbac-restore-fixture.json \
  mcom-pggraph-poc-cognee-2-1 python /tmp/llm-acl-smoke.py
work=$(mktemp -d)
MCOM_PGGRAPH_EXPECTED_IMAGE=mcom-pggraph-rollback-fencing:1.6.7-local \
  python3 poc/postgres-graph/hardening/run-coordinator-rollback-fault.py >"$work/fenced-rollback.jsonl"
```

The runner must exit zero with every `outcome` check true. Reuse its expected
image setting for the partial-write runner. The foreground receipt only covers
plain `raw_data` text in this staging image; a missing graph or vector chunk
returns HTTP 409 instead of a completed receipt. [Verification results](../../memory-bank/phase-1-pggraph-rollback-fencing.md)
