<a href="deploy/multi-dataset/README.md">
  <img src="assets/brain.svg" width="100%" alt="The letters B, R, A, I and N as a warehouse. One robot puts crates on a belt, the letters scan, check and store them, and a second robot picks them up on the other side.">
</a>

# com-brain

**One memory that Claude Code and Codex share, on your own machine.** A decision confirmed in one session can be looked up in the next, whichever agent is asking.

[Set it up](deploy/multi-dataset/README.md#first-time-setup) &nbsp;&nbsp; [Connect an agent](deploy/multi-dataset/README.md#connect-codex-or-claude) &nbsp;&nbsp; [Add a project](deploy/multi-dataset/README.md#attach-another-repository) &nbsp;&nbsp; [Restore or move it](deploy/multi-dataset/README.md#restore-on-a-new-host)

<br>

## Why it exists

**Problem**<br>
Every new session starts blank. Decisions get explained again, and what one agent learned stays out of reach of the other.

**What holds it**<br>
Each project keeps its notes in its own dataset, and every account has its own rights. Owner can write, Reader can only look things up, and the server refuses the rest.

**Where it is now**<br>
Running on one Mac, with three datasets and two accounts. It is built on [Cognee](https://github.com/topoteretes/cognee), PostgreSQL and MCP.

<br>

## How a note travels

<img src="assets/flow.svg" width="100%" alt="Six stops between an agent and the database. Agents: Claude Code and Codex write and look things up over MCP. MCP bridge: carries one account key and refuses any dataset not on its list. Gateway: one local address, and if the first API is down, the second answers. Access: Owner can write, Reader can only read, and the server decides. Cognee: splits each note into chunks and links them in a graph. PostgreSQL: vectors, graph and accounts sit in one database.">

An agent gets three tools, and each one needs the dataset's UUID.

| Tool | What it does |
| --- | --- |
| `remember` | Saves a note, and reports success only when the write has completed |
| `recall` | Finds notes by meaning. Use `CHUNKS` to look up facts |
| `dataset_count` | Counts the items in a dataset, which is a quick way to check access |

<br>

## Start it

You need Docker, Python 3.9 or later, [uv](https://docs.astral.sh/uv/), and a model proxy listening on port `18080`. For an empty machine, follow the [first-time setup](deploy/multi-dataset/README.md#first-time-setup).

Once it is set up, run this from the repository root to start the service and check its health:

```sh
docker compose --env-file deploy/multi-dataset/.env -f deploy/multi-dataset/compose.yaml up -d --no-build --wait
python3 deploy/multi-dataset/monitor.py
```

| Service | Local address |
| --- | --- |
| UI and login | `http://shared-memory.localhost:42864/local-login` |
| Gateway API | `http://shared-memory.localhost:18110` |
| API 1 and API 2 | `http://127.0.0.1:18111` and `http://127.0.0.1:18112` |

Every port listens on this machine only.

> [!NOTE]
> `.mcp.json` and `.codex/config.toml` hold an absolute path from my machine. On a new checkout, point both at your own copy of `deploy/multi-dataset/mcp-run.sh`, then open a new session.

> [!WARNING]
> Do not run `docker compose down -v` here. On the older stacks it deletes the volumes that are kept for rollback.

<br>

## Give a project its own memory

Create a dataset, then run this with your project's path, the dataset's name and its UUID:

```sh
./scripts/apply-to-project.py /path/to/project my-project-memory --dataset-id "$DATASET_ID"
```

It adds the skill, the instructions and the MCP entries for both agents, and stops if the project already has Cognee settings that conflict. The [full steps](deploy/multi-dataset/README.md#attach-another-repository) cover access rights and the credential file.

<br>

## Find your way around

| Folder | What is inside |
| --- | --- |
| [`deploy/multi-dataset`](deploy/multi-dataset/README.md) | The running service: setup, accounts, backup, restore and traffic metrics |
| [`memory-bank`](memory-bank/README.md) | Decisions, test results and failures along the way, in Vietnamese |
| [`poc`](poc) | The trials behind those decisions, including fault and load tests |
| [`scripts`](scripts) | Connects another project to the service, plus helpers from the first stack |
| [`deploy/example-v1`](deploy/example-v1/README.md) | An earlier deployment, stopped and kept for rollback |

The first version of the stack is described in [legacy-stack-readme.md](memory-bank/legacy-stack-readme.md).

<br>

## License

[MIT](LICENSE). Cognee, which this repo installs and patches, keeps its own [Apache 2.0 license](https://github.com/topoteretes/cognee/blob/main/LICENSE).

<br>

Built by [Mofy](https://codehand.github.io/), a business builder in Ho Chi Minh City. Have a process to fix or a product to start? Write to [tamthanh770@gmail.com](mailto:tamthanh770@gmail.com).
