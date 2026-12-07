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

## First-time setup

Use Docker with `docker compose` and support for `up --wait`, Python 3.9+
on the host, and free loopback ports `18110`, `18111`, `18112`, and `42864`.
Docker needs access to the pinned base images. FastEmbed downloads its model
on first use if the storage volume has no cached copy.

Run the coding proxy separately on host port `18080`. The API containers
reach `http://host.docker.internal:18080/openai/responses` and request
`gpt-5.6-sol`. Obtain a client key for that model from the proxy operator and
set it as `CPW_KEY_HUMAN`. On the existing host, `cpw-host-bridge` forwards
port `18080` to `coding-proxy:8080`. Docker Desktop and OrbStack resolve
`host.docker.internal` automatically. On Linux Docker Engine, set
`extra_hosts: ["host.docker.internal:host-gateway"]` for both API services in
a local Compose override. Add its `-f` argument after the base file in
`shared_compose` below and make the proxy listener reachable from the Docker
bridge.

These steps start an empty instance. To keep the existing datasets and ACLs,
follow [Restore on a new host](#restore-on-a-new-host).

1. From the repository root, copy the shared stack's environment template.
   Set three independent random values for the database password, system user
   password, and JWT secret (for example, run `openssl rand -hex 32` separately
   for each). Fill in `CPW_KEY_HUMAN` from the proxy operator.

   ```sh
   test ! -e deploy/multi-dataset/.env && test ! -L deploy/multi-dataset/.env &&
     install -m 600 deploy/multi-dataset/.env.example deploy/multi-dataset/.env
   ```

2. On a host without the two shared-memory volumes, build the API and UI
   images and start the stack. Both APIs use the image built by `cognee-1`.

   ```sh
   shared_compose() {
     docker compose --env-file deploy/multi-dataset/.env -f deploy/multi-dataset/compose.yaml "$@"
   }
   (
     set -eu
     shared_compose config --quiet
     volumes=$(docker volume ls --format '{{.Name}}')
     for volume in mcom-shared-memory-postgres mcom-shared-memory-storage; do
       if printf '%s\n' "$volumes" | grep -Fxq "$volume"; then
         printf 'Volume already exists: %s\n' "$volume" >&2
         exit 1
       fi
     done
     shared_compose build cognee-1 frontend
     docker volume create mcom-shared-memory-postgres
     docker volume create mcom-shared-memory-storage
     shared_compose up -d --no-build --wait
     shared_compose ps
     curl -fsS http://127.0.0.1:18110/health
     curl -fsS -o /dev/null http://shared-memory.localhost:42864/local-login
   )
   ```

   Check container logs with `shared_compose logs --tail=100 cognee-1 cognee-2 ui-proxy frontend`
   if startup or health checks fail. For proxy errors during writes, verify
   container access to port `18080` and that the proxy accepts the configured
   key, model and Responses endpoint.

3. Sign in to the [UI](http://shared-memory.localhost:42864/local-login) with
   `example-v1-system@example.com` and the `DEFAULT_USER_PASSWORD` you set.
   The UI's write controls are configured for the deployed accounts below. For
   the empty instance, create a dataset and use it through MCP.

   Open the [local API docs](http://127.0.0.1:18110/docs). Use **Try it out**
   on `POST /api/v1/auth/login` with the same email as `username`. In
   **Authorize**, enter the returned `access_token` in **BearerAuth**.
   Call `POST /api/v1/datasets` with `{"name":"local-memory"}` and keep the
   returned `id` for the [MCP setup](#connect-codex-or-claude).
   The first `dataset_count` should return `0`. With a working proxy, use
   `remember` to store one test fact, check a completed receipt, and find it
   again with `recall` using `CHUNKS`.

The monitor and scheduled backup are configured for the deployed three-dataset
instance. Use the health and MCP checks above for the empty instance.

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

`mcp-run.sh` starts a per-user stdio bridge as a host process with
[`uv`](https://docs.astral.sh/uv/). Its pinned dependencies are in
`mcp_server.py.lock`; the first start downloads them into the uv cache. The
bridge exits when its client session closes, and it reaches the gateway at
`http://127.0.0.1:18110`. It uses
`~/.config/m-com-brain/mcp/shared-memory-owner.env` by default. Set
`SHARED_MEMORY_MCP_CREDENTIAL_FILE` to the full path to
`shared-memory-reader.env` for a Reader client. The files hold distinct API
keys, the gateway URL, and the three
allowed UUIDs; each is mode `0600`. No key or password is committed. The bridge
offers `remember(data, dataset_id, node_set=None)`,
`recall(query, dataset_id, ...)`, and `dataset_count(dataset_id)`. Always
pass dataset UUIDs. Every MCP write has at least one node set. Pass a stable
group such as `node_set=["architecture"]` to organize notes in the graph's
**Sources** filter. Omitted or empty lists use `project-memory`. The bridge
forwards the group names to Cognee as separate multipart form values.
When a write has no completed receipt, reconcile count and content before
retrying.

### Connect Codex or Claude

1. Sign in to the [local API docs](http://127.0.0.1:18110/docs) as the account
   the client should use. Use the login and BearerAuth steps above. Call
   `POST /api/v1/auth/api-keys` with a name such as `{"name":"local-mcp"}`.
   Keep the returned `key` in a private credential file. For restored accounts,
   use the existing role-specific files from the backup.
2. Create the private directory with `mkdir -p -m 700 ~/.config/m-com-brain/mcp`.
   Use `umask 077` before creating the bridge's default credential file,
   `~/.config/m-com-brain/mcp/shared-memory-owner.env`, with mode `0600`.
   For a Reader, create `shared-memory-reader.env` with the Reader's key and use
   its full path as `SHARED_MEMORY_MCP_CREDENTIAL_FILE`.

   ```dotenv
   COGNEE_API_URL=http://127.0.0.1:18110
   COGNEE_DATASET_IDS=<dataset UUID or comma-separated UUIDs>
   COGNEE_API_KEY=<key returned by Cognee>
   ```

3. Run `pwd` from the repository root. On a new checkout, set the `command`
   in `.codex/config.toml` and `.mcp.json` to the absolute path to
   `deploy/multi-dataset/mcp-run.sh` under that root. To use a non-default key
   file, add `SHARED_MEMORY_MCP_CREDENTIAL_FILE` with its absolute path in
   `mcp_servers.cognee.env` (Codex) or `mcpServers.cognee.env` (Claude).
   Open a new session in the client, trust the project if prompted, and enable
   the project MCP server. For an empty instance, pass your new dataset UUID
   explicitly to the tools.
4. Ask the client to call `cognee.dataset_count` with that UUID and check the
   returned item count. You can also verify the bridge with the Postman CLI
   from the repository root after setting `DATASET_ID` to your dataset UUID.

   ```sh
   postman mcp tools call dataset_count --arg "dataset_id=$DATASET_ID" \
     --command ./deploy/multi-dataset/mcp-run.sh --allow-stdio --json
   ```

   For a Reader check, add `--command-env "SHARED_MEMORY_MCP_CREDENTIAL_FILE=$HOME/.config/m-com-brain/mcp/shared-memory-reader.env"`.
   Use the dataset count to check authentication and access, then run `recall`
   with a focused query on a known fact to check retrieval.

### Attach another repository

1. Choose a dataset in [the table above](#shared-memory-service-on-port-42864)
   or create a new one through the [shared gateway's API docs](http://127.0.0.1:18110/docs).
   On the current deployment, `example-v1-owner-4e27909a@example.com` can
   create a dataset through this API. The [Datasets page](http://shared-memory.localhost:42864/datasets)
   lists and filters existing datasets and has no create action. After creating
   a dataset in the API docs, refresh that page to see it.

   In the API docs, call `POST /api/v1/auth/login` with the Owner email as
   `username` and its password. Paste the returned `access_token` into
   **Authorize → BearerAuth**. Use `GET /api/v1/users/me` to check that the
   response contains the intended email, then call `POST /api/v1/datasets`
   with `{"name":"my-project-memory"}`. HTTP 200 returns the dataset's `id`
   and `ownerId`. Save the `id` as `DATASET_ID` for the project setup below.

2. For an existing member of the same tenant, grant access via
   `POST /api/v1/permissions/datasets/{principal_id}?permission_name=read`
   with the member's user UUID as `principal_id` and `["<dataset UUID>"]` as
   the JSON body. Grant additional `write`, `delete`, or `share` permissions
   individually as needed. Check that the dataset appears in
   `GET /api/v1/datasets` under the intended account.

   The scheduled checks expect the deployment's current dataset inventory.
   To include a new dataset in those checks, coordinate the inventory update
   in `monitor.py` and `backup.py` with its read grant to the shared Reader.
   The cold-backup check also requires completed processing on every dataset
   in that inventory.

3. From the shared-memory repository, generate the project configuration with
   the target directory and the dataset name. For the new dataset, also
   supply the UUID returned by the API.

   ```sh
   ./scripts/apply-to-project.py /path/to/other-repo codex-smoke-test
   ./scripts/apply-to-project.py /path/to/other-repo my-project-memory --dataset-id "$DATASET_ID"
   ```

   Run the command for your chosen dataset. It adds the project skill,
   instructions and MCP entries, and stops if existing Cognee settings
   conflict. Set `SHARED_MEMORY_MCP_CREDENTIAL_FILE` in both MCP configs to
   select a project-specific credential, or edit the default Owner credential
   if all clients that use it should have the same dataset list. See
   [Connect Codex or Claude](#connect-codex-or-claude) for the env file format
   and configuration keys. The selected file must include the project's UUID
   in `COGNEE_DATASET_IDS`, even when the account already has access in Cognee.
   If the MCP process says it is not allowed to access the dataset, check
   that list and restart the client after updating it. Verify the result with
   `dataset_count` in a new session opened in the target repository.
   For a new dataset, a count of `0` and an empty `recall` result are expected.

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
```

The private `.env` is mode `0600` and Git-ignored. PostgreSQL and storage use
the external volumes `mcom-shared-memory-postgres` and
`mcom-shared-memory-storage`. Never use `down -v` on any of the three stacks.

Run `python3 deploy/multi-dataset/backup.py` during a quiet window. It checks
that both APIs agree on every dataset's status, count, and
data IDs, waits 15 seconds for a quiet period, stops both APIs and PostgreSQL,
archives the two volumes, then restarts and compares again. It copies the
service environment and MCP credentials into a mode-`0700` backup directory.
By default it writes to `~/.config/m-com-brain/backups/shared-memory-<UTC timestamp>`.
`monitor.py` checks both APIs, gateway, UI, disk space, and the latest backup's
SHA256 and age. On the existing host, LaunchAgents schedule monitor every five
minutes and backup daily at 00:30 local time.

### API traffic in Grafana

The gateway publishes Prometheus metrics at `http://127.0.0.1:18113/metrics`.
It counts completed `/api/v1/` requests from MCP and HTTP clients by operation
and HTTP status class, and records gateway request duration in seconds. Common
routes have named operations such as `remember`, `recall`, `get_data`,
`dataset_count` and `update`. Other routes are grouped by HTTP method.
The gateway also counts requests per dataset UUID using the datasets
Cognee authorized while handling the request. The authorized dataset list
populates the filter by name. Metrics omit request queries, bodies and keys.

The counters cover requests through port `18110`. Browser calls identified by
the local Shared Memory UI's Origin or Referer, CORS preflights, health probes,
and requests sent directly to ports `18111` or `18112` are outside this count.
Counters start at zero on a gateway restart. Prometheus retains earlier samples
according to its retention setting.

On the existing OrbStack host, add this job under `scrape_configs` in the
local Coding Proxy Prometheus config and reload Prometheus.

```yaml
- job_name: mcom-shared-memory
  static_configs:
    - targets: ["host.docker.internal:18113"]
```

Import [grafana-traffic.json](grafana-traffic.json) into the existing Grafana
with Prometheus datasource UID `cpw-prometheus`. Use **Dataset**, **Thao tác**
and the time range to see request counts, 4xx and 5xx responses, and p95
latency. The dataset filter lists names observed within the selected time
range. **All** uses the gateway-wide counters and counts each request once.
A request involving several authorized datasets counts once under each.
Calls that fail before dataset authorization contribute to the gateway-wide
counters. Dataset-level history starts when the feature is deployed.
Attribution tracks up to 16 datasets per response and up to 64 distinct
datasets per gateway process.

For an existing deployment, rebuild the API image with `shared_compose build
cognee-1` and start the replicas with the new image one at a time, standby
first. Validate and reload the gateway with
`docker compose exec ui-proxy nginx -g 'load_module modules/ngx_http_js_module.so;' -s reload`
using the shared deployment's Compose config and env file. Re-import the
dashboard with the same UID to expose the new filter.

## Restore on a new host

Use a separate host or Docker daemon with all four shared-memory ports free.
Use the same CPU architecture and PostgreSQL image for this physical volume
backup. Pause writes on the source if you are taking a final backup for a
move. Copy the complete backup directory privately into
`~/.config/m-com-brain/backups/` on the destination. It contains account
passwords, API keys and the service environment.

1. Use the repository revision from `source_commit` in `manifest.json`, so
   Compose can find the build contexts and nginx config. Set and export
   `BACKUP_DIR` to the absolute path of the copied backup. From the repository
   root, verify the backup before creating volumes.

   ```sh
   PYTHONPATH=deploy/multi-dataset PYTHONDONTWRITEBYTECODE=1 python3 - "$BACKUP_DIR" <<'PY'
   import json
   from pathlib import Path
   import sys
   from backup import KEY_FILES, VOLUMES, digest

   root = Path(sys.argv[1])
   manifest = json.loads((root / "manifest.json").read_text())
   files = manifest["files"]
   required = {"service.env", "compose.yaml", "accounts.json", *VOLUMES,
               *(f"mcp/{name}" for name in KEY_FILES)}
   if not required.issubset(files) or manifest["before"] != manifest["after"]:
       raise SystemExit("Backup is incomplete or the before/after snapshots differ")
   if manifest["volumes"] != VOLUMES:
       raise SystemExit("Backup volume names differ from the shared stack")
   if (root / "compose.yaml").read_bytes() != Path("deploy/multi-dataset/compose.yaml").read_bytes():
       raise SystemExit("Use the repository revision recorded in manifest.json")
   for name, expected in files.items():
       if digest(root / name) != expected:
           raise SystemExit(f"Checksum or size mismatch: {name}")
   print("Backup files verified")
   PY
   ```

2. With the `shared_compose` function from [setup](#first-time-setup)
   defined in your shell, restore the private files and unpack the two
   archives into new volumes. This block refuses to reuse existing data and
   stops on errors.

   ```sh
   (
     set -eu
     private_dir="$HOME/.config/m-com-brain"
     volumes=$(docker volume ls --format '{{.Name}}')
     for volume in mcom-shared-memory-postgres mcom-shared-memory-storage; do
       if printf '%s\n' "$volumes" | grep -Fxq "$volume"; then
         printf 'Volume already exists: %s\n' "$volume" >&2
         exit 1
       fi
     done
     for file in deploy/multi-dataset/.env "$private_dir/production-example-backend-server-v1-accounts.json" \
       "$private_dir/mcp/shared-memory-owner.env" "$private_dir/mcp/shared-memory-reader.env" \
       "$private_dir/mcp/shared-memory-key-ids.json"; do
       if [ -e "$file" ] || [ -L "$file" ]; then
         printf 'File already exists: %s\n' "$file" >&2
         exit 1
       fi
     done
     umask 077
     mkdir -p "$private_dir/mcp"
     install -m 600 "$BACKUP_DIR/service.env" deploy/multi-dataset/.env
     install -m 600 "$BACKUP_DIR/accounts.json" "$private_dir/production-example-backend-server-v1-accounts.json"
     for file in shared-memory-owner.env shared-memory-reader.env shared-memory-key-ids.json; do
       install -m 600 "$BACKUP_DIR/mcp/$file" "$private_dir/mcp/$file"
     done
     shared_compose config --quiet
     shared_compose build cognee-1 frontend
     restore_volume() {
       docker volume create "$1"
       docker run --rm --mount "type=volume,src=$1,dst=/restore" \
         --mount "type=bind,src=$BACKUP_DIR,dst=/backup,readonly" \
         alpine:3.20 tar -xzpf "/backup/$2" -C /restore
     }
     restore_volume mcom-shared-memory-postgres postgres-volume.tar.gz
     restore_volume mcom-shared-memory-storage storage.tar.gz
     shared_compose up -d --no-build --wait
   )
   ```

   Keep the backup intact if a step fails. Inspect the files and volumes
   created by the failed run before retrying on an empty target. Bring up the
   destination coding proxy for indexing or graph completion after the move.

3. Before sending writes to the restored stack, compare the dataset UUIDs,
   statuses, counts and data IDs on both APIs with the backup manifest.

   ```sh
   PYTHONPATH=deploy/multi-dataset PYTHONDONTWRITEBYTECODE=1 python3 - "$BACKUP_DIR" <<'PY'
   import json
   from pathlib import Path
   import sys
   from backup import reader_key, snapshots

   manifest = json.loads((Path(sys.argv[1]) / "manifest.json").read_text())
   if snapshots(reader_key()) != manifest["after"]:
       raise SystemExit("Restored API snapshots differ from the backup manifest")
   print("Both APIs match the backup manifest")
   PY
   ```

   Sign in to the UI with both restored accounts and confirm that both can
   view the datasets. Check the role permissions on a disposable dataset:
   Owner can create and delete it, and Reader can read it after being granted
   access. Sign in to the local API docs as Reader and confirm HTTP 403 for
   `POST /api/v1/add` (use the disposable UUID as `datasetId` and a short
   `raw_data` string) and `DELETE /api/v1/datasets/{dataset_id}`. Use the
   grant procedure in [Attach another repository](#attach-another-repository).
   Then verify `dataset_count` and a known `CHUNKS` query with the restored
   keys using [the MCP check](#connect-codex-or-claude).
   Run `python3 deploy/multi-dataset/monitor.py` for the ongoing health checks.
   Its backup-age check uses the original backup timestamp, so take a new
   backup during a quiet window if the copied backup is over 24 hours old.

The former `m-com-brain` and `mcom-example-v1` stacks are stopped, while their
volumes and backups are retained for rollback. Restarting an old stack would
expose stale data and old endpoints; compare new writes before any rollback.
