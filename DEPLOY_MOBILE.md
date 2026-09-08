# Dùng trên điện thoại qua Render Free

Chạy trên Render giúp mở tool bằng HTTPS khi PC tắt. Giữ cập nhật Google Sheets; không chạy kiểm tra BOQ. File bản vẽ vẫn ở Dropbox.

## Giới hạn miễn phí

- App ngủ sau 15 phút không dùng, mở lại thường mất khoảng một phút.
- Render có thể restart app; hệ thống hiện chưa có phục hồi tự động khi tiến trình bị dừng giữa chừng. Nếu bị ngắt lúc chuyển, kiểm tra DUMP, thư mục đích, Rev và Google Sheets trước khi gửi tiếp.
- Gói miễn phí có giới hạn giờ chạy, lưu lượng và build. Không phù hợp nếu cần cam kết hoạt động liên tục. Không thêm phương thức thanh toán nếu muốn tránh phí vượt mức; dịch vụ có thể bị tạm ngưng khi hết hạn mức.
- Chỉ chạy 1 instance, 1 worker. Không chạy script PC đồng thời với bản web trên cùng hồ sơ.

## Đưa lên server

1. Đưa nội dung thư mục app lên repository GitHub PRIVATE. Dùng gói source đã lọc bí mật, không tải toàn thư mục làm việc lên GitHub.
2. Đăng nhập Render, chọn New > Web Service và kết nối repository.
3. Runtime: Docker. Nếu repository chứa trực tiếp nội dung app, để Root Directory trống. Nếu chứa thư mục PTX_Mobile_Transmittal, đặt Root Directory là PTX_Mobile_Transmittal.
4. Chọn instance Free. Không chọn gói có phí.
5. Trong Environment, dùng Add from .env để nhập nội dung cấu hình cloud được chuẩn bị riêng trên máy. Đây là dữ liệu bí mật, không đưa vào repository hoặc chat.
6. Health Check Path: /healthz. Tạo dịch vụ và chờ trạng thái Live.
7. Mở URL HTTPS do Render cấp trên điện thoại, đăng nhập và kiểm tra kết nối. Thử một file của Job test, xác nhận file đích, archive và Google Sheets.
8. Sau khi thử đạt, lưu URL vào màn hình chính bằng chức năng Add to Home Screen của trình duyệt điện thoại.

## Cấu hình cloud

Giữ APP_USERNAME, APP_PASSWORD, DROPBOX_APP_KEY, DROPBOX_APP_SECRET, DROPBOX_REFRESH_TOKEN, DROPBOX_PROJECTS_ROOT và các URL Google Sheets từ cấu hình đã chạy thành công.

Dùng FLASK_SECRET_KEY riêng cho server, SESSION_COOKIE_SECURE=true và ENABLE_GOOGLE_SHEETS=true. Credential Google dùng GOOGLE_SERVICE_ACCOUNT_B64; đường dẫn D:/... trên PC không tồn tại ở server.

Nếu dùng Blueprint, render.yaml đã đặt plan: free. Secret chỉ điền trong Dashboard. NEW_SHEET_SHARE_WITH_EMAIL dùng email cần được chia sẻ khi tạo BOQ Sheet cho Job mới; không bật chia sẻ công khai.

Tài liệu: https://render.com/docs/free và https://render.com/docs/configure-environment-variables
