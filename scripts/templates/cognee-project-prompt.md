<!-- cognee-project-memory:start -->
## Cognee memory for this project

Use the project `cognee-memory` skill when a task needs a prior project
decision, preference, or history, or when a confirmed fact should persist.

- Before relying on a prior decision, call Cognee `recall` with
  `dataset_id="{{DATASET_ID}}"` for `{{DATASET}}`.
- For a confirmed, durable fact, call Cognee `remember` with
  `dataset_id="{{DATASET_ID}}"`. Keep it concise and self-contained. Do not
  store credentials or whole transcripts.
- Inspect the write result. If indexing fails, report the failure instead of
  saying the fact was saved.
- If Cognee is unavailable, start the shared stack in the m-com-brain
  repository's `deploy/multi-dataset/README.md`.
<!-- cognee-project-memory:end -->
