---
name: cognee-memory
description: Use for this project's persistent memory when recalling prior decisions, preferences, or history, or saving a confirmed fact for later Codex and Claude sessions.
---

# Cognee project memory

Use the `cognee` MCP server configured in this repository. Both Codex and
Claude share the dataset `m-com-brain`. Always specify it: Cognee otherwise
chooses a separate default dataset for each MCP client.

## Recall

Call `recall(query="...", datasets="m-com-brain")` before relying on a past
project decision, preference, or conversation fact. Ask a focused question.
Use `search_type="CHUNKS"` when you need retrieved source text without an LLM
answer; the default route may need a configured LLM key. Treat an empty result
as absence of evidence, not proof that a decision never existed.

## Remember

For a confirmed, durable fact, call
`remember(data="...", dataset_name="m-com-brain", self_improvement=False)`.
Write one short self-contained statement with enough context to be useful in a
new session. Exclude secrets, access tokens, passwords, and raw transcripts.
Omit `session_id` so Cognee writes permanent graph memory.

If the write runs in the background, call
`cognify_status(dataset_name="m-com-brain")` until processing finishes. For a
foreground write, inspect the returned status. If it fails, report the error
and do not claim persistence. When practical, verify with a focused `recall`
using `search_type="CHUNKS"` and the same dataset.

## Scope

This skill tells the agents when and how to use the existing project MCP
connection. It does not capture every turn automatically. Structural code
discovery belongs to codebase-memory-mcp.
