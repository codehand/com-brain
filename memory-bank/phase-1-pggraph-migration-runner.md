# PostgreSQL graph: migration runner trên graph có nội dung

**Ngày:** 2026-11-23. **Môi trường:** Docker-in-Docker cô lập, hai API Cognee
`1.6.7-local`, một Postgres/pgvector, Ollama, image hardening project-local.
Không thay đổi stack production. Host còn khoảng 86 GiB sau khi dựng staging,
trên ngưỡng dự trữ 50 GiB.

## Kịch bản và kết quả

`llm-acl-smoke.py` tạo shared/private dataset với ba lần `remember/cognify`
thật, kiểm tra recall, graph và ACL trên cả hai API. Script
[`rehearse-migration.py`](../poc/postgres-graph/hardening/rehearse-migration.py)
chọn shared dataset có node/edge, lấy fingerprint nội dung graph, rồi trong
một transaction bỏ tám provenance column và đưa revision từ
`pgvector_hnsw_indexes` về `namespace_edge_type_point_ids`. Đây là **mô phỏng
schema cũ**: dữ liệu gốc được tạo bằng image mới, không phải bản sao của một
installation Cognee cũ.

Script giữ `ACCESS EXCLUSIVE` trên `graph_edge`, xác nhận lock đã được cấp,
rồi gọi `apply_all_migrations(data_target="postgres_graph_provenance_columns")`
qua [`migration-runner-client.py`](../poc/postgres-graph/hardening/migration-runner-client.py)
trong API 1. DDL trên `graph_node` đi trước; DDL trên `graph_edge` hết
`statement_timeout=30s`. Runner trả `result=failed`, ghi
`migration_last_error` chứa `statement timeout`, giữ revision cũ. Sau khi nhả
lock, cả tám column và sáu index vẫn vắng mặt, fingerprint node/edge không đổi:
transaction DDL đã rollback phần thực hiện trước lỗi.

Retry runner áp dụng đúng `postgres_graph_provenance_columns`, tạo đủ tám
column và sáu index, xóa lỗi, giữ fingerprint. Chạy lại target đó trả danh
sách migration rỗng. Nâng tiếp đến `head` áp dụng ba revision kế tiếp và
giữ fingerprint `dfeb382400da84684ed36e2e310b7a62` cho shared dataset
`dd7d9ff5-0f0c-543a-aea2-45804f5fb469`. Revision cuối là
`pgvector_hnsw_indexes`, `migration_last_error IS NULL`.

Sau migration, `verify-restore.py --post-restore-write` xác nhận user, grant,
UUID, data item, CHUNKS, graph, ACL và một lần ghi mới có thể recall từ **cả
hai API**. `graph-context-smoke.py` xác nhận GRAPH_COMPLETION/ACL trên cả hai
API và schema vật lý: shared có 6 node/3 edge, private có 2 node/1 edge.
Shared graph sau ghi mới có 2 node và 1 edge với `source_ref_keys` không rỗng.

## Giới hạn và bước kế tiếp

- Bài này chứng minh runner, version stamp, transaction rollback và retry cho
  một schema dựng lại. Chưa chứng minh nâng cấp một backup được tạo bằng
  image Cognee pre-provenance thật hay nâng cấp qua nhiều version image.
- `postgres_demo` vẫn là adapter upstream đánh dấu demo; image vá cục bộ vẫn
  có nghĩa vụ bảo trì khi upstream đổi source.
- Các cổng tải đồng thời ở mức API, lỗi các bước graph/vector/relational khác,
  xóa dataset đồng thời và giới hạn UI toàn diện vẫn chưa đạt.

**Quyết định:** chỉ tiếp tục PoC; backend PostgreSQL graph vẫn **NO-GO
production**. Bước kế tiếp là dựng fixture từ image Cognee cũ tương thích,
backup lạnh rồi nâng cấp image và chạy lại runner/verifier. Nếu không tìm được
image cũ có schema thích hợp, ghi rõ giới hạn và chuyển sang cổng tải API.

Bước thử bằng backup từ image chính thức đã được thực hiện ở hai đường nâng cấp. [Kết quả](./phase-1-pggraph-real-image-upgrade.md)
