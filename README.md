# m-com-brain: shared local Cognee memory

The active service is `mcom-shared-memory`, with two Cognee APIs, one PostgreSQL
database, and one UI. It contains three datasets and uses dataset ACLs for the
Owner and Reader accounts.

## Get started

- [Set up an empty local instance](deploy/multi-dataset/README.md#first-time-setup) to try the UI and MCP with a new dataset.
- [Restore or move the existing instance](deploy/multi-dataset/README.md#restore-on-a-new-host) to keep its datasets, user accounts and permissions.
- [Connect Codex or Claude](deploy/multi-dataset/README.md#connect-codex-or-claude) and [attach another repository](deploy/multi-dataset/README.md#attach-another-repository).

## Existing deployment

| Service | Local address |
| --- | --- |
| UI and login | `http://shared-memory.localhost:42864/local-login` |
| Gateway API | `http://shared-memory.localhost:18110` |
| API 1 / API 2 | `http://127.0.0.1:18111` / `http://127.0.0.1:18112` |

| Dataset | UUID | Items migrated |
| --- | --- | ---: |
| `example-backend-server-v1-memory-5dcec5f9` | `169b69f8-901a-521d-bc14-f6483c8d072c` | 28 |
| `codex-smoke-test` | `c636655f-de91-5077-a428-32aacf50022d` | 2 |
| `m-com-brain` | `3c37a4ee-ace8-5f28-bfa0-eecb2dfa3892` | 18 |

New project memories can increase these counts after cutover.

On a prepared host, start or check the deployed service from the repository root.

```sh
docker compose --env-file deploy/multi-dataset/.env -f deploy/multi-dataset/compose.yaml up -d --no-build --wait
python3 deploy/multi-dataset/monitor.py
```

Codex and Claude use the project-scoped `cognee` MCP entry, which runs
`deploy/multi-dataset/mcp-run.sh` under this OS user's Owner key. The bridge
accepts the three UUIDs above; the backend still enforces each key's ACL.
The example backend project uses its own dataset UUID on the same service.
Open new Codex/Claude sessions to load the updated MCP configuration.

The former `m-com-brain` (`42853`) and `mcom-example-v1` (`42854`) deployment
instructions are archived in [legacy-stack-readme.md](memory-bank/legacy-stack-readme.md)
and [deploy/example-v1/README.md](deploy/example-v1/README.md). Their Docker
volumes and backups are retained for rollback; do not run `down -v`.
