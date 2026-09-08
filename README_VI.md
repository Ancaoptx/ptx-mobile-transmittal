# PTX Mobile Transmittal

Bản web mobile **tách riêng hoàn toàn** khỏi `SCRIPTS` trong Dropbox công ty. Bản PC cũ không bị sửa.

## Phạm vi hiện tại

- Chuyển bản vẽ/file thống kê trên Dropbox, lưu revision cũ và cập nhật số liệu Google Sheets theo luồng cũ. Giữ `ENABLE_GOOGLE_SHEETS=true` để BOQ nhận số liệu Excel mới.
- Chưa tích hợp bước kiểm tra/đối chiếu của `boq_check.py`.
- Chỉ ghi vùng dữ liệu Excel vào worksheet vừa duplicate; giữ công thức template ngoài vùng đó.
- Nếu chuyển file mới thất bại rõ ràng, app thử đưa các bản cũ về vị trí hiện hành. Nếu kết quả API không xác định hoặc khôi phục lỗi, app báo `needs_review` kèm đường dẫn cần kiểm tra.
- `google_pending` nghĩa là file Dropbox đã chuyển nhưng Google Sheets chưa cập nhật xong; không coi đây là hoàn tất BOQ. Hiện chưa có nút thử lại riêng bước Google Sheets.
- Giữ cấu hình **1 worker, 1 instance** như Dockerfile. Khóa thao tác chỉ bảo vệ các yêu cầu trong cùng tiến trình; tránh chạy script PC hoặc sửa cùng bản vẽ trong lúc app đang chuyển. Chưa có nhật ký phục hồi tự động nếu server bị tắt đột ngột.

Kiểm thử tự động: `python -m pip install pytest` rồi `python -m pytest -q` trong thư mục app. Các kiểm thử dùng Dropbox/Google Sheets giả lập, không chuyển hồ sơ thật.

## Nó làm gì

1. Đọc `/DUMP` trong Dropbox.
2. Parse tên file theo logic PTX cũ: Job, Drawing, Revision, Pour.
3. Tìm đúng Job folder trong `PTX Projects`.
4. Chọn thư mục đích:
   - PDF → `1. Drawings and Document Register/1.1 PTX Drawings/PDF`
   - DWG → `.../CAD`
   - XLS/XLSX/XLSM → `3. BOQ & Schedule/<drawing series>`
   - CPT → `2. Design/RAM models`
5. Nếu cùng Drawing + Pour đã tồn tại, file cũ được đưa vào `Rev X/YYYY-MM-DD/`.
6. Nếu revision đang gửi thấp hơn revision hiện có, app bắt buộc tick xác nhận.
7. Move file từ DUMP sang thư mục Job bằng Dropbox API.
8. Nếu Google Sheets bật, giữ workflow BOQ Master Sheet / `append_data` / `reo_template` / `pt_template` tương ứng với script cũ.

> Bản mobile có hỗ trợ `.xlsx`. `PTX_file_info.py` cũ đã hiểu `.xlsx`, và DUMP thực tế của anh đang có `.xlsx`, dù `Files Transmittalold.py` chưa đưa `.xlsx` vào tất cả nhánh xử lý.

## Riêng tư

- Source code **không cần đặt trong Dropbox công ty**.
- App có login riêng bằng `APP_USERNAME` + `APP_PASSWORD`.
- Dropbox token và Google credential chỉ đặt trong secret environment của server.
- Không commit `.env` hoặc `client_secret.json` lên GitHub.
- Quản trị viên Dropbox vẫn có thể thấy các thao tác file của tài khoản Dropbox theo audit log của hệ thống. App không cố che hoạt động đó.

## Cấu hình cần có

### 1) Dropbox

Tạo Dropbox API app có quyền đọc/ghi nơi chứa `PTX Projects` và lấy:

- `DROPBOX_APP_KEY`
- `DROPBOX_APP_SECRET`
- `DROPBOX_REFRESH_TOKEN`

Có sẵn `get_dropbox_refresh_token.py` để lấy refresh token một lần trên PC.

Đặt `DROPBOX_PROJECTS_ROOT` đúng đường dẫn API. Từ ảnh Windows của anh, thử trước:

`/An Cao/PTX Projects`

Nếu app báo không thấy folder, thử:

`/PTX Projects`

`DROPBOX_PATH_ROOT_MODE=auto` đã được thêm cho Dropbox Business: nếu đường dẫn bắt đầu bằng home path kiểu `/An Cao/...`, app sẽ tự dùng team root namespace. Có thể ép `home` hoặc `root` nếu cần.

### 2) Google Sheets

Không đưa `client_secret.json` vào source public.

Có 2 cách:

- private server: đặt file ở server rồi set `GOOGLE_SERVICE_ACCOUNT_FILE=/path/client_secret.json`
- cloud host: chạy `python encode_google_secret.py`, lấy chuỗi kết quả đặt vào secret env `GOOGLE_SERVICE_ACCOUNT_B64`

Service account phải tiếp tục có quyền vào Google Master Sheet và Template Sheet cũ.

### 3) Login

Đặt:

- `APP_USERNAME=an`
- `APP_PASSWORD=<mật khẩu dài riêng của anh>`
- `FLASK_SECRET_KEY=<chuỗi random dài>`

## Test trên PC trước khi deploy

1. Copy `.env.example` → `.env`
2. Điền credential
3. Double-click `run_local.bat`
4. Mở `http://127.0.0.1:8000`
5. Chỉ test với 1 file mẫu trong DUMP trước.

## Deploy để dùng bằng điện thoại

Project có sẵn `Dockerfile` và `render.yaml`. Có thể host bằng Render hoặc bất kỳ host Docker/Python nào có HTTPS.

Sau khi deploy, điện thoại chỉ cần mở URL HTTPS của app, đăng nhập và bấm `RUN TRANSMITTAL`.

## Điểm khác có chủ ý so với code cũ

- Không dùng `ctypes`, `tkinter`, `easygui` hoặc đường dẫn Windows.
- Không đụng vào thư mục `SCRIPTS` dùng chung.
- Revision thấp hơn không hiện popup Windows mà thành checkbox xác nhận trên mobile.
- Tránh lỗi recursive archive khi cùng file bị thay nhiều lần trong cùng ngày bằng thư mục giờ `HHMMSS` nếu cần.
- Script cũ tạo Google Sheet mới rồi share `anyone=writer`. Bản mobile mặc định **không** làm public. Nếu thật sự cần hành vi cũ, đặt `NEW_SHEET_SHARE_ANYONE_WRITER=true`; tốt hơn là dùng `NEW_SHEET_SHARE_WITH_EMAIL=<email của anh>`.

## Trước khi dùng production

Test 3 case với bản sao hoặc Job test:

1. File revision mới hơn → file cũ vào `Rev X/YYYY-MM-DD`, file mới vào home.
2. File revision thấp hơn → app phải bắt xác nhận.
3. XLSX/PDF → kiểm tra `append_data` và sheet mới trong BOQ Master Sheet.
