# Cognee local: hai instance, một kho memory

Đây là tài liệu lưu trữ của stack cũ trên cổng `42853`. Xem
[hướng dẫn stack hiện tại](../deploy/multi-dataset/README.md) để cài mới,
kết nối MCP hoặc gắn repo khác.

Stack này chạy hai Cognee API (`cognee-1`, `cognee-2`) trên cùng Postgres/pgvector và Neo4j. Dữ liệu nguồn nằm trong volume Cognee dùng chung. MCP server kết nối `cognee-1` qua API; Codex và Claude dùng MCP trong phạm vi project này.

Neo4j bật APOC Core qua `NEO4J_PLUGINS`. Healthcheck kiểm tra procedure `apoc.create.addLabels`, mà Cognee cần khi lập chỉ mục graph.

## Khởi động

Yêu cầu Docker Engine và Docker Compose. Image Cognee khá lớn nên lần tải đầu có thể lâu.

```bash
./scripts/init.sh
docker compose up -d
docker compose ps
curl -f http://127.0.0.1:18000/health
curl -f http://127.0.0.1:18002/health
curl -f http://127.0.0.1:18001/health
curl -f http://127.0.0.1:42853/api/runtime-config
```

| Dịch vụ | Địa chỉ local |
| --- | --- |
| Cognee API 1 | `http://127.0.0.1:18000` |
| Cognee API 2 | `http://127.0.0.1:18002` |
| Cognee MCP (HTTP) | `http://127.0.0.1:18001/mcp` |
| Cognee Web UI | `http://cognee.localhost:42853` |

Mở UI tại `http://cognee.localhost:42853` để trình duyệt dùng cùng hostname với API. Đăng nhập bằng email `default_user@example.com` và mật khẩu `DEFAULT_USER_PASSWORD` trong `.env`. Lấy mật khẩu bằng `sed -n 's/^DEFAULT_USER_PASSWORD=//p' .env`. Nếu trang đăng nhập điền sẵn `default_password`, hãy thay bằng mật khẩu trong `.env`.

UI dùng image chính thức đã pin trong `Dockerfile.ui`; một số bundle của image còn cố định `localhost:8000`, nên bước build thay địa chỉ đó bằng `cognee.localhost:18000`. `ui-proxy` chỉ phục vụ truy cập API từ container UI và không mở cổng ra host.

Dataset `example-backend-server-v1-memory-5dcec5f9` có [service riêng bật ACL](../deploy/example-v1/README.md)
và ba tài khoản Owner/Editor/Reader trên cùng máy. UI riêng ở
`http://example-memory.localhost:42854`; tài khoản và mật khẩu của service này
khác stack UI mặc định ở `42853`.
[Đánh giá tại thời điểm triển khai](./example-v1-assessment.md) xác nhận gate cho
một dataset trên localhost và giữ quyết định NO-GO với dịch vụ dùng chung.

Các cổng chỉ bind trên `127.0.0.1`; API hiện chạy chế độ một người dùng không xác thực. Không public các cổng này ra mạng ngoài nếu chưa thêm xác thực và TLS.

## LLM và embedding

Mặc định Cognee dùng GLiNER và `fastembed` local. Model được tải ở lần sử dụng đầu. Claude và Codex là *client* của Cognee; subscription của chúng không tự cấp API key cho phần trích xuất/sinh câu trả lời của Cognee.

Muốn Cognee dùng Anthropic API, thêm vào `.env`:

```dotenv
LLM_PROVIDER=anthropic
LLM_MODEL=anthropic/claude-sonnet-5
LLM_API_KEY=your-anthropic-api-key
```

Embedding vẫn dùng `fastembed` local, không cần OpenAI key. Sau khi đổi `.env`, chạy `docker compose up -d --force-recreate cognee-1 cognee-2`. Không nên đổi embedding model trên kho dữ liệu đã tạo vì vector cũ và mới có thể không tương thích.

## Sao lưu và chuyển máy

```bash
./scripts/backup.sh
```

Script dừng stack để chụp nhất quán ba Docker volume (`Postgres`, `Neo4j`, `Cognee storage`), ghi archive vào `backups/<UTC timestamp>/`, lưu cả `.env`, Compose, cấu hình UI, scripts và cấu hình project cho Codex/Claude, rồi khởi động lại. Trong lúc sao lưu API sẽ tạm ngừng. Archive chứa dữ liệu và mật khẩu, cần giữ riêng tư.

Chép **toàn bộ thư mục backup** sang máy khác cùng kiến trúc CPU, có Docker, rồi chạy ngay trong thư mục backup đó:

```bash
cd <UTC timestamp>
./scripts/restore.sh .
```

Restore chỉ chạy khi ba volume `m-com-brain-*` chưa tồn tại để tránh ghi đè dữ liệu. Giữ nguyên phiên bản image trong `compose.yaml` của backup khi chuyển máy. Đây là bản sao lạnh của file database; nếu chuyển giữa kiến trúc CPU khác nhau hoặc nâng major version Postgres/Neo4j, cần xuất/nhập dữ liệu theo định dạng logic của từng database thay vì dùng archive này.

## Vận hành

```bash
docker compose logs -f cognee-1 cognee-2 cognee-mcp
docker compose stop
docker compose up -d
```

`docker compose down` giữ volume. Không dùng `docker compose down -v` trừ khi muốn xoá dữ liệu.

## Codex và Claude trong project này

Codex đọc `.codex/config.toml` khi chạy trong repo đã được trust. Cấu hình này cho phép ba tool `remember`, `recall`, `cognify_status` trong project, kể cả khi chính sách phê duyệt của phiên là `never`. Claude đọc `.mcp.json`; `.claude/settings.json` bật server `cognee` cho project. Chạy `docker compose up -d` trước khi mở phiên mới; kiểm tra kết nối bằng `codex mcp get cognee` hoặc `claude mcp list` trong thư mục project.

`AGENTS.md`, `CLAUDE.md` và skill dùng chung trong `.agents/skills/cognee-memory/` hướng dẫn hai agent gọi `recall` khi cần quyết định cũ và `remember` khi có thông tin đã xác nhận cần giữ lâu dài. `.claude/skills` trỏ đến cùng skill. Cả hai dùng dataset `m-com-brain` để chia sẻ memory. Skill giúp agent chọn lúc dùng MCP; nó không tự ghi lại mọi lượt hội thoại. [Plugin tự động cho Claude](https://github.com/topoteretes/cognee-integrations/tree/main/integrations/claude-code) và [Codex](https://github.com/topoteretes/cognee-integrations/tree/main/integrations/codex) là tích hợp khác, có hook thu thập phiên và cấu hình runtime riêng.

Không có MCP/plugin Cognee nào được cài vào cấu hình global. File `.claude/settings.local.json` nếu có là cấu hình riêng của máy và không được commit.

## Áp dụng cho project khác trên cùng máy

Script trong repo hiện cấu hình kết nối đến shared memory. Dùng lệnh trong
[hướng dẫn gắn repo khác](../deploy/multi-dataset/README.md#attach-another-repository).

Từ thư mục `m-com-brain`, chạy với đường dẫn project đích:

```bash
./scripts/apply-to-project.py /duong/dan/toi/project-khac
```

Script tự tạo tên dataset riêng từ tên và đường dẫn project, rồi in tên đó khi hoàn tất. Nếu muốn chọn tên cố định để dùng lại sau khi chuyển project sang máy/đường dẫn khác, truyền đối số thứ hai:

```bash
./scripts/apply-to-project.py /duong/dan/toi/project-khac ten-project-memory
```

Lệnh này copy skill từ `.agents/skills/cognee-memory` sang project đích, tạo liên kết skill cho Claude, thêm prompt vào `AGENTS.md` và `CLAUDE.md`, rồi cấu hình Cognee MCP trong `.codex/config.toml`, `.mcp.json` và `.claude/settings.json`. Nó giữ các hướng dẫn và MCP server khác đã có, không ghi vào cấu hình global, và chạy lại không thêm prompt trùng. Nếu cấu hình Cognee hiện có khác endpoint này, lệnh dừng để bạn xem và ghép thủ công.

Sau đó mở phiên Codex/Claude **mới** trong project đích. Lần đầu, Codex cần bạn trust thư mục project và Claude cần bạn chấp nhận server MCP khai báo trong `.mcp.json`. Đây là bước xác nhận của từng client cho project mới; script không thay đổi trust của máy.

```bash
cd /duong/dan/toi/project-khac
codex
claude
codex mcp get cognee
claude mcp get cognee
```

Thoát hai phiên đầu sau khi xác nhận rồi chạy các lệnh `mcp get`. Cả hai phải trỏ tới `http://127.0.0.1:18001/mcp`; Claude báo `Connected` sau khi bạn chấp nhận server. Cognee stack trong repo này phải đang chạy trên cùng máy. Dataset được in bởi script (hoặc tên bạn chọn) được tạo khi ghi lần đầu. Để kiểm tra, yêu cầu Claude hoặc Codex lưu một câu thử vào dataset đó, đọc lại bằng `recall`, rồi mở phiên mới và hỏi lại nội dung vừa lưu.

Concept đã chốt và kế hoạch phân quyền cho dịch vụ dùng chung nằm trong [`memory-bank/`](./README.md). Tại thời điểm viết hướng dẫn này, stack `42853` chưa bật xác thực hoặc access control.
