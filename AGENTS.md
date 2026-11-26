# Cognee memory for this project

This repository connects to the local Cognee MCP server through `.codex/config.toml`.
Use the project skill in `.agents/skills/cognee-memory/SKILL.md` when a task needs
past project decisions or the user asks to save a lasting fact.

- Before answering a question about earlier decisions, preferences, or project
  history, call Cognee `recall` with
  `dataset_id="3c37a4ee-ace8-5f28-bfa0-eecb2dfa3892"`.
- After a decision or convention is confirmed and useful in future sessions,
  call Cognee `remember` with
  `dataset_id="3c37a4ee-ace8-5f28-bfa0-eecb2dfa3892"`. Store a concise,
  self-contained fact; never store credentials or whole transcripts.
- Check the result of a write. If indexing fails, report the failure and do not
  say the fact has been saved.
- Cognee is for persistent project memory. Use codebase-memory-mcp for
  structural code queries when it is available.

If Cognee is unavailable, start the stack described in
`deploy/multi-dataset/README.md`.
