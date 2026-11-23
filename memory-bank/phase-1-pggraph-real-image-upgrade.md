# Nâng cấp PostgreSQL graph từ backup của image Cognee cũ

Ngày 2026-11-23. Dữ liệu thử nghiệm được tạo bằng image chính thức của Cognee, pin theo digest. Mỗi archive được restore vào một Docker daemon khác với daemon tạo dữ liệu. Đích là image hardening `1.6.7-local`, ID `sha256:9823b3e8402fdda17dd62b9643526a2e8cfde36a5295cf39c53f95ef68800405`. Hai đầu dùng cùng embedding `all-minilm:22m` qua Ollama và cùng model chat `llama3.2:3b`. [Runbook](../poc/postgres-graph/README.md#upgrade-from-a-historical-cognee-image)

## Cognee 1.2.2 trước provenance

- Image gốc tạo hai graph trong database riêng theo UUID dataset. Graph shared có 6 node và 4 edge. Graph private có 3 node và 2 edge. Cả hai có revision `namespace_edge_type_point_ids`, chưa có cột và index provenance. Image `1.2.2` nhận file văn bản qua multipart và cần URL Ollama `/v1`. [Mã nguồn graph 1.2.2](https://github.com/topoteretes/cognee/tree/v1.2.2/cognee/infrastructure/databases/graph/postgres)
- Backup lạnh có **11.115.696 byte**, SHA256 `4d951f6a7fd25801d8d5ecde2e8b6e0b467918026947c69841c4f55757ec6d32`. Preflight có **71,19 GiB** trống, yêu cầu **50,09 GiB**. Snapshot ngay sau restore trùng snapshot nguồn, gồm UUID, vị trí lưu graph, revision, số node/edge và fingerprint nội dung. Volume Cognee từ image cũ thuộc root, nên đã đổi chủ volume staging sang `cognee` trước khi chạy image đích.
- Runner áp dụng `postgres_graph_provenance_columns` cho cả hai dataset. Mỗi graph nhận đủ **8 cột và 6 index**. Runner áp dụng tiếp ba revision đến `pgvector_hnsw_indexes`. `migration_last_error` trống và fingerprint graph không đổi ở cả hai mốc.
- Hai API đích đạt kiểm tra user, grant, UUID, data item, CHUNKS, GRAPH_COMPLETION, quyền từ chối và vị trí vật lý của graph. Editor ghi mới từ API 2 và cả hai API đọc lại được. Graph shared tăng lên 8 node và 5 edge sau lần ghi. Các cột nguồn mới vẫn rỗng trên graph cũ, phù hợp với việc Cognee tiếp tục dùng chế độ provenance của graph đã tồn tại. Bài thử chưa kiểm tra hành vi xóa hoặc rollback theo provenance. [Cơ chế đánh dấu provenance](https://github.com/topoteretes/cognee/blob/8853378eae5366addb064e758e560a456146ae1a/cognee/infrastructure/databases/provenance/markers.py)

## Cognee 1.5.3 với shared schema

Image chính thức `1.5.3` đã hỗ trợ shared schema và có provenance. Nguồn gồm hai dataset có dữ liệu, mỗi dataset mang schema `ds_<UUID>` trong database `cognee`. Cả hai đang ở `rekey_fork_document_ids`. Backup có **11.285.707 byte**, SHA256 `6dfb8626d4d8167816fd4ac3931b893b89b27b6b650dd107f38d47d7c8451e50`.

Preflight có **79,69 GiB** trống, yêu cầu **50,09 GiB**. Snapshot sau restore trùng nguồn. Runner chỉ áp dụng `pgvector_hnsw_indexes` cho mỗi dataset. Sau migration, graph shared vẫn có 8 node và 6 edge, graph private có 6 node và 7 edge. Fingerprint của node, edge và giá trị provenance đều giữ nguyên. `migration_last_error` trống.

Hai API đích đạt kiểm tra UUID, data item, grants, CHUNKS, GRAPH_COMPLETION và quyền truy cập. Editor ghi mới trên API 2, cả hai API đọc lại được. Graph shared tăng lên 10 node và 7 edge, tất cả có `source_ref_keys`. Graph private và fingerprint provenance của nó giữ nguyên.

## Phạm vi bằng chứng

Các tag ổn định được đối chiếu cho thấy `1.2.2` có graph trước provenance, `1.3.0` đã có provenance và `1.5.0` đã có shared schema. Vì vậy hai bài thử giữ nguyên cách bố trí lưu trữ của từng bản nguồn. Việc chuyển dữ liệu từ database riêng sang shared schema cần một bài thử riêng nếu quyết định dùng phương án đó. [Handler shared schema 1.5.0](https://github.com/topoteretes/cognee/blob/v1.5.0/cognee/infrastructure/databases/graph/postgres/PostgresGraphSharedDatasetDatabaseHandler.py)

Lần chạy nguồn dùng bài ACL đầy đủ, nhưng recall trên API cũ làm chậm việc xuất fixture. Để dùng đúng graph đã ghi, fixture được dựng lại từ ba file dữ liệu gốc và ID trong database. Chỉ mật khẩu của ba tài khoản giả được cấp lại. Quyền, dataset, node và edge giữ nguyên. Runbook dùng chế độ tạo fixture ngay sau ba lần ghi để lần chạy sau không cần bước này. Toàn bộ kiểm tra ACL và recall đầy đủ chạy trên image đích sau restore.

**Kết quả.** Cả hai đường nâng cấp đạt trên staging. PostgreSQL graph vẫn **NO-GO production** cho đến khi kiểm tra các cổng tải API và xử lý lỗi còn lại. [Các cổng hardening](./phase-1-pggraph-hardening.md#việc-còn-thiếu-trước-quyết-định-production)
