#!/usr/bin/env python3
"""Point the known example-backend-server-v1 client files to shared memory."""

from pathlib import Path
import sys


TARGET = Path("/Users/mofy/ws/src/gitlab.com/next-eco/example-backend-server-v1")
OLD_RUNNER = "/Users/mofy/orca/projects/m-com-brain/deploy/example-v1/mcp-run.sh"
NEW_RUNNER = "/Users/mofy/orca/projects/m-com-brain/deploy/multi-dataset/mcp-run.sh"
OLD_README = "/Users/mofy/orca/projects/m-com-brain/deploy/example-v1/README.md"
NEW_README = "/Users/mofy/orca/projects/m-com-brain/deploy/multi-dataset/README.md"


def prepare(path, replacements):
    old = path.read_text()
    new = old
    for before, after in replacements:
        if before not in new:
            raise RuntimeError(f"Expected text missing from {path}: {before!r}")
        new = new.replace(before, after)
    return path, new


def main():
    if not TARGET.is_dir():
        raise RuntimeError(f"Target project is missing: {TARGET}")
    edits = [
        prepare(TARGET / ".codex/config.toml", [(OLD_RUNNER, NEW_RUNNER)]),
        prepare(TARGET / ".mcp.json", [(OLD_RUNNER, NEW_RUNNER)]),
    ]
    for name in ("AGENTS.md", "CLAUDE.md"):
        edits.append(prepare(TARGET / name, [
            ("on the dedicated example-v1 service", "on the shared-memory service at 42864"),
            ("start the dedicated example-v1 stack", "start the shared-memory stack"),
            (OLD_README, NEW_README),
        ]))
    edits.append(prepare(TARGET / ".agents/skills/cognee-memory/SKILL.md", [
        ("dedicated example-v1 stdio bridge", "shared-memory stdio bridge"),
        ("Always pass this UUID; the bridge rejects other datasets.",
         "Always pass this UUID for this project; Cognee enforces its ACL."),
    ]))
    for path, content in edits:
        path.write_text(content)
        print(path)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Cutover stopped: {error}", file=sys.stderr)
        raise SystemExit(1)
