# Quy trình nâng cấp image Cognee vá cho PostgreSQL graph

Áp dụng cho bản vá `postgres_demo` trên Docker-in-Docker. Source upstream vẫn ghi
adapter này là demo, chưa production-ready. Project đã chọn tự duy trì bản vá
để tiếp tục trên staging; quy trình này chưa phải lệnh cutover production.
Theo [quyết định backend](../../memory-bank/phase-1-pggraph-backend-decision.md),
`mofy` là owner vận hành và `mofy-team` review các lần nâng cấp.

## Trước khi đổi version

1. Ghi commit project, digest image Cognee gốc, image staging hiện tại, revision
   migration và cấu hình pool/LLM. Không in hoặc commit `.env` hay Compose
   config có key.
2. Tạo cold backup staging và thử `inspect`, `preflight`, `restore` trên daemon
   **mới** theo [README](./README.md#cold-backup-and-restore-gate). Giữ bản
   backup được xác minh tới khi các bài kiểm chứng sau nâng cấp đạt.
3. Review release note và diff upstream của từng file trong
   [`patch.py`](./hardening/patch.py). Cập nhật digest trong
   [`Dockerfile.hardening`](./Dockerfile.hardening) và từng SHA256 nguồn trước
   khi đổi patch; không bỏ kiểm hash để ép build thành công.

## Gate trên image mới

1. Build image trong DIND sạch, chạy `py_compile`, `git diff --check`, smoke
   ba write, `CHUNKS`, graph context, ACL/revoke và failover trên hai API.
2. Diễn tập nâng cấp từ backup của image cũ có dữ liệu, kiểm UUID, owner,
   grant, item, graph, vector, provenance và migration revision. Chạy lại
   migration để kiểm idempotency; thử lỗi DDL và retry nếu source migration
   thay đổi.
3. Với coding proxy Responses, bật coordination, rollback fencing, SIGKILL
   recovery, API load và proxy overlays. Chạy
   `hardening/run-cpw-sustained.py` ba lần, mỗi lần một workdir mới. Mọi lượt
   phải không lỗi/pool timeout, p95 `remember` ≤ 60 giây, PG peak ≤ 80 và
   verifier không có storage difference hay unknown chưa đối chiếu.
4. Chạy bốn tổ hợp `run-coordinator-partial-faults.py` và
   `run-coordinator-rollback-fault.py --replay` trên **cùng image**. Tất cả
   `outcome` phải true. Lặp lại local Responses latency/503 simulation nếu
   adapter, SDK hoặc retry policy thay đổi.
5. Review log, capacity, host reserve ≥ 50 GiB và toàn bộ diff trước khi
   quyết định release. Ghi image ID, số liệu và các giới hạn vào memory-bank.

Nếu gate bất kỳ trượt, giữ image cũ và không chuyển production. Backup/restore
đã được thử là đường rollback dữ liệu; đổi tag image đơn thuần không rollback
được migration hoặc write đã commit. Một release production còn cần kế hoạch
di chuyển dữ liệu, danh tính từng người, MCP/UI và quyết định backend riêng.
