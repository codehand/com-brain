# Reporter timing cho tải nhiều write và nhiều dataset

Ngày 2026-11-23. Task T1 của vòng cải thiện độ trễ `remember` trên staging.
Reporter cũ giả định mỗi pha có đúng ba write và so chồng lấp local cognify
lock giữa hai API mà không tách dataset. Vì vậy nó dừng ở pha duy trì có 16
write, và báo sai ở pha chia dataset dù hai writer xử lý hai dataset khác nhau.

## Thay đổi

- Client tải ghi `layout` cho mọi request `remember`, kể cả request lỗi.
  Reporter vẫn đọc được log cũ khi write thành công nhờ `layout` trong receipt.
- Reporter chấp nhận số write thực tế của từng pha và kiểm tra marker/receipt
  duy nhất, cùng layout và có request tương ứng.
- Phép kiểm tra chồng lấp khóa giữa hai API chạy theo từng layout/dataset.
  JSON giữ trường tổng cũ và thêm kết quả theo layout; từng write cũng ghi
  layout để phân tích thời gian model và chờ khóa.

## Kiểm chứng

Chạy staging với image SIGKILL recovery, 10 user, hai pha ngắn và cửa sổ lên
lịch ghi duy trì **60 giây**. Đây là kiểm tra reporter, không thay thế gate tải
180 giây. API và verifier xác nhận 14 write trên cả hai API, không thấy chênh
lệch storage.

| Pha | Write được reporter ghép | Chồng lấp cũ khi gộp dataset | Chồng lấp theo từng dataset |
| --- | ---: | ---: | ---: |
| Cùng dataset | 3 | 0 s | `shared`: 0 s |
| Chia hai dataset | 3 | 5,8278 s | `shared`: 0 s; `private`: 0 s |
| Duy trì 60 giây | 8 | 27,8758 s | `shared`: 0 s; `private`: 0 s |

Mọi write thành công có đủ timing `remember`, `add`, `cognify` và khóa; reporter
ghép 17 lời gọi Ollama. Ca đối chứng sửa tạm một interval local cognify lock
để hai API chồng lấp trên dataset `private` đã bị `--require-coordination`
từ chối đúng. Hàm đối chiếu layout cũng đọc được file client cũ với 3/3/16
write từ lần tải 180 giây trước. `py_compile` và `git diff --check` đạt.

Chạy reporter sau bài tải khi hai API vẫn đang dùng cùng container:

```sh
python3 poc/postgres-graph/hardening/report-remember-profile.py \
  "$work" --require-coordination >"$work/profile.json"
```

Log thử này ở `/tmp/mcom-profile-reporter-t1/` trên máy thử. Lần tải 180 giây
trước chỉ còn JSON client; timing server của container cũ đã mất khi staging
được tạo lại, nên không thể chạy lại reporter đầy đủ trên lần đó.
