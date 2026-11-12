<!-- cognee-project-memory:start -->
## Cognee memory for this project

Use the project `cognee-memory` skill when a task needs a prior project
decision, preference, or history, or when a confirmed fact should persist.

- Before relying on a prior decision, call Cognee `recall` with
  `datasets="{{DATASET}}"`.
- For a confirmed, durable fact, call Cognee `remember` with
  `dataset_name="{{DATASET}}"`. Keep it concise and self-contained. Do not
  store credentials or whole transcripts.
- Inspect the write result. If indexing fails, report the failure instead of
  saying the fact was saved.
- If Cognee is unavailable, report that the local MCP stack must be started.
<!-- cognee-project-memory:end -->
