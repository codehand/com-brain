#!/usr/bin/env python3
"""Add project-scoped Cognee MCP, skill, and prompts to another repository."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parents[1]
MCP_URL = "http://127.0.0.1:18001/mcp"
SKILL_NAME = "cognee-memory"
PROMPT_START = "<!-- cognee-project-memory:start -->"
PROMPT_END = "<!-- cognee-project-memory:end -->"
APPROVED_TOOLS = ("remember", "recall", "cognify_status")


def read_text(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""


def section_body(text, section):
    match = re.search(r"(?m)^\s*\[" + re.escape(section) + r"\]\s*$", text)
    if not match:
        return None
    rest = text[match.end() :]
    next_section = re.search(r"(?m)^\s*\[", rest)
    return rest[: next_section.start()] if next_section else rest


def updated_codex_config(path):
    original = read_text(path)
    server = section_body(original, "mcp_servers.cognee")
    if server is None and re.search(r"(?m)^\s*mcp_servers\.cognee(?:\.|\s*=)", original):
        raise ValueError(f"{path}: Cognee uses an unsupported TOML layout; merge it manually")

    additions = []
    if server is None:
        additions.append(f'[mcp_servers.cognee]\nurl = "{MCP_URL}"')
    elif not re.search(r'^\s*url\s*=\s*[\"\']' + re.escape(MCP_URL) + r'[\"\']\s*$', server, re.M):
        raise ValueError(f"{path}: existing Cognee URL differs from {MCP_URL}")

    for tool in APPROVED_TOOLS:
        name = f"mcp_servers.cognee.tools.{tool}"
        body = section_body(original, name)
        if body is None:
            additions.append(f'[{name}]\napproval_mode = "approve"')
        elif not re.search(r'^\s*approval_mode\s*=\s*[\"\']approve[\"\']\s*$', body, re.M):
            raise ValueError(f"{path}: existing approval mode for {tool} differs")

    if not additions:
        return original
    return original.rstrip() + ("\n\n" if original.strip() else "") + "\n\n".join(additions) + "\n"


def updated_prompt(path, prompt):
    original = read_text(path)
    if PROMPT_START in original or PROMPT_END in original:
        if prompt not in original:
            raise ValueError(f"{path}: existing Cognee prompt differs; review it manually")
        return original
    return original.rstrip() + ("\n\n" if original.strip() else "") + prompt


def json_object(path):
    if not path.exists():
        return {}
    result = json.loads(read_text(path))
    if not isinstance(result, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return result


def updated_mcp_config(path):
    config = json_object(path)
    servers = config.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise ValueError(f"{path}: mcpServers must be an object")
    expected = {"type": "http", "url": MCP_URL}
    if "cognee" in servers and servers["cognee"] != expected:
        raise ValueError(f"{path}: existing Cognee server differs")
    servers["cognee"] = expected
    return json.dumps(config, ensure_ascii=False, indent=2) + "\n"


def updated_claude_settings(path):
    config = json_object(path)
    enabled = config.setdefault("enabledMcpjsonServers", [])
    if not isinstance(enabled, list) or not all(isinstance(item, str) for item in enabled):
        raise ValueError(f"{path}: enabledMcpjsonServers must be a string array")
    if "cognee" not in enabled:
        enabled.append("cognee")
    return json.dumps(config, ensure_ascii=False, indent=2) + "\n"


def validate_skill_destination(target, skill_text):
    skill_path = target / ".agents/skills/cognee-memory/SKILL.md"
    if skill_path.exists() and read_text(skill_path) != skill_text:
        raise ValueError(f"{skill_path}: existing skill differs; review it manually")

    claude_skills = target / ".claude/skills"
    if claude_skills.is_symlink():
        if claude_skills.resolve() != (target / ".agents/skills").resolve():
            raise ValueError(f"{claude_skills}: symlink points outside this project's skills")
        return skill_path, None
    if claude_skills.exists() and not claude_skills.is_dir():
        raise ValueError(f"{claude_skills}: expected a directory or project-local symlink")
    claude_link = claude_skills / SKILL_NAME
    if claude_link.is_symlink():
        if claude_link.resolve() != skill_path.parent.resolve():
            raise ValueError(f"{claude_link}: existing symlink points elsewhere")
        return skill_path, None
    if claude_link.exists():
        raise ValueError(f"{claude_link}: existing Claude skill would be overwritten")
    return skill_path, claude_link


def validate_project_paths(target, paths):
    for path in paths:
        if not path.resolve().is_relative_to(target):
            raise ValueError(f"{path}: destination points outside the target project")


def write_if_changed(path, content):
    if path.exists() and read_text(path) == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def default_dataset(target):
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", target.name).strip("._-")[:40] or "project"
    suffix = hashlib.sha256(str(target).encode("utf-8")).hexdigest()[:8]
    return f"{slug}-memory-{suffix}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="Existing target project directory")
    parser.add_argument("dataset", nargs="?", help="Dataset shared by Claude and Codex (default: derived from the project path)")
    args = parser.parse_args()

    if not args.project.is_dir():
        parser.error("project must be an existing directory")
    target = args.project.resolve()
    if target == SOURCE_ROOT:
        parser.error("target must be a different project")
    dataset = args.dataset or default_dataset(target)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", dataset):
        parser.error("dataset must use letters, digits, dots, underscores or hyphens")

    skill_template = read_text(SOURCE_ROOT / ".agents/skills/cognee-memory/SKILL.md")
    skill_text = skill_template.replace("m-com-brain", dataset)
    prompt_template = read_text(SOURCE_ROOT / "scripts/templates/cognee-project-prompt.md")
    prompt = prompt_template.replace("{{DATASET}}", dataset)

    # Resolve every conflict before writing any file.
    skill_path, claude_link = validate_skill_destination(target, skill_text)
    changes = {
        target / "AGENTS.md": updated_prompt(target / "AGENTS.md", prompt),
        target / "CLAUDE.md": updated_prompt(target / "CLAUDE.md", prompt),
        target / ".codex/config.toml": updated_codex_config(target / ".codex/config.toml"),
        target / ".mcp.json": updated_mcp_config(target / ".mcp.json"),
        target / ".claude/settings.json": updated_claude_settings(target / ".claude/settings.json"),
    }
    validate_project_paths(target, [skill_path, *changes, *([claude_link] if claude_link else [])])

    write_if_changed(skill_path, skill_text)
    for path, content in changes.items():
        write_if_changed(path, content)
    if claude_link is not None:
        claude_link.parent.mkdir(parents=True, exist_ok=True)
        claude_link.symlink_to("../../.agents/skills/cognee-memory", target_is_directory=True)
    print(f"Cognee project integration ready: {target} (dataset={dataset})")
    print("Open new Codex and Claude sessions in the target project to trust it and approve its MCP server.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
