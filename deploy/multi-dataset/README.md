# Shared memory service on port 42864

`mcom-shared-memory` is the sole active Cognee deployment for this machine.
Its API gateway uses API 1 and falls back to API 2. Both APIs share PostgreSQL,
pgvector, graph schemas, and storage. All host ports bind `127.0.0.1`.

- UI: `http://shared-memory.localhost:42864/local-login`
- Gateway: `http://shared-memory.localhost:18110`
- Direct APIs: `http://127.0.0.1:18111` and `http://127.0.0.1:18112`
- Tenant: `mofy-team`

| Dataset | UUID on this service | Items at cutover | Source |
| --- | --- | ---: | --- |
| `example-backend-server-v1-memory-5dcec5f9` | `169b69f8-901a-521d-bc14-f6483c8d072c` | 28 | Cold volume backup of `42854`; UUID and data IDs preserved |
| `codex-smoke-test` | `c636655f-de91-5077-a428-32aacf50022d` | 2 | Raw text from old `42853` dataset `67d593f5-865a-5cd9-80c0-f2d0a229aa88` |
| `m-com-brain` | `3c37a4ee-ace8-5f28-bfa0-eecb2dfa3892` | 18 | Raw text from old `42853` dataset `c1803358-4e4a-546e-9dc5-d5eac4322371` |

The two imported datasets have new UUIDs and data item IDs. Every source text
item's MD5 content hash was matched before and after import; both datasets
were cognified, and Reader `CHUNKS` search returned results on both APIs. The
empty old dataset that duplicated the example-v1 name was not imported.
Operational notes written after cutover increase the live `m-com-brain` count.

## Accounts and MCP

The two active human accounts are:

| Role | Email | Permissions on all three datasets |
| --- | --- | --- |
| Owner | `example-v1-owner-4e27909a@example.com` | read, write, delete, share |
| Reader | `example-v1-reader-4e27909a@example.com` | read |

Their passwords are in the private mode-`0600` file
`~/.config/m-com-brain/production-example-backend-server-v1-accounts.json`.
The restored Editor account was disabled on this service to preserve its
historical data records; it cannot log in. An internal system user remains for
service administration. Reader write and delete returned HTTP 403 on a
disposable dataset, which Owner then deleted.

`mcp-run.sh` starts a per-user stdio bridge inside the Docker network. It uses
`~/.config/m-com-brain/mcp/shared-memory-owner.env` by default. Set
`SHARED_MEMORY_MCP_CREDENTIAL_FILE` to `shared-memory-reader.env` for a Reader
client. The files hold distinct API keys, the gateway URL, and the three
allowed UUIDs; each is mode `0600`. No key or password is committed. The bridge
offers `remember(data, dataset_id)`, `recall(query, dataset_id, ...)`, and
`dataset_count(dataset_id)`. Always pass UUIDs. When a write has no completed
receipt, reconcile count and content before retrying.

The repository's `.codex/config.toml` and `.mcp.json` point the `cognee` entry
at this bridge. Existing Codex/Claude sessions must be restarted to pick up
the new configuration. The example backend project was also updated to use
this bridge while retaining its example-v1 UUID.

### Recall reliability

Use `CHUNKS` for factual project lookup. For complete lists, run several
targeted queries and reconcile the returned records and commit dates; one broad
semantic query may still miss an item. In the example-v1 dataset, a broad
GRAPH_COMPLETION question about HTTP routes retrieved only old `/health` and
`/version` nodes even with `top_k=20`, while targeted graph queries found the
new login and user routes. A broad CHUNKS query also missed the login route;
an explicit auth/users query found it. Do not treat one completion answer as an
exhaustive inventory.

The bridge uses a fresh session for every GRAPH_COMPLETION call and passes
`scope=graph`, so earlier questions and answers cannot appear in the next
graph context. It returns a caution with graph results. Existing MCP processes
must restart to load this bridge change.

## Start, inspect, and back up

From this repository's root:

```sh
docker compose --env-file deploy/multi-dataset/.env -f deploy/multi-dataset/compose.yaml up -d --no-build --wait
docker compose --env-file deploy/multi-dataset/.env -f deploy/multi-dataset/compose.yaml ps
python3 deploy/multi-dataset/monitor.py
python3 deploy/multi-dataset/backup.py
```

The private `.env` is mode `0600` and Git-ignored. PostgreSQL and storage use
the external volumes `mcom-shared-memory-postgres` and
`mcom-shared-memory-storage`. Never use `down -v` on any of the three stacks.

`backup.py` checks that both APIs agree on every dataset's status, count, and
data IDs, waits 15 seconds for a quiet period, stops both APIs and PostgreSQL,
archives the two volumes, then restarts and compares again. It copies the
service environment and MCP credentials into a mode-`0700` backup directory.
The current full backup is
`~/.config/m-com-brain/backups/shared-memory-20261126T024138Z` and contains
28, 2, and 19 items. `monitor.py` checks both APIs, gateway, UI, disk space,
and the latest backup's SHA256 and age. LaunchAgents schedule monitor every
five minutes and backup daily at 00:30 local time.

The former `m-com-brain` and `mcom-example-v1` stacks are stopped, while their
volumes and backups are retained for rollback. Restarting an old stack would
expose stale data and old endpoints; compare new writes before any rollback.
