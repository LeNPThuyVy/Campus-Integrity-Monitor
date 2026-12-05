# Kịch Bản Quay Video Sản Phẩm Dự Thi — HUIT Data Science Challenge 2026 (Hạn nộp: 06/12)

**Thời lượng khuyến nghị:** 5–6 phút (đủ mạch KHDL từ Bài toán → Dữ liệu → Mô hình → Demo Web/Desktop → Đánh giá & Hạn chế).

---

## Chuẩn bị trước khi quay
1. Chạy `data_science/generate_eda_charts.py --seed 42` để sẵn 5 ảnh PNG trong `data_science/outputs/` (mở sẵn trên trình xem ảnh hoặc chèn vào slide).
2. Khởi chạy hệ thống:
   - Terminal 1: `powershell -ExecutionPolicy Bypass -File scripts\start-api.ps1` (FastAPI cổng `8001`).
   - Terminal 2: `powershell -ExecutionPolicy Bypass -File scripts\start-laravel-web.ps1` (Web Laravel cổng `8080`).
   - *(Khuyến nghị)* Import sẵn 5 file Excel trong `demo_web/` (`01_KHOA` → `05_VIPHAM`) theo [HUONG_DAN_DEMO_WEB.md](file:///t:/OneDrive/Backup/My_Document/GRADUATION_PROJECT_GITHUB_MANAGAMENT/Campus-Integrity-Monitor/demo_web/HUONG_DAN_DEMO_WEB.md) để các bảng Khoa/Lớp, Heatmap và Điều phối lên đầy đủ số liệu đẹp.
   - Mở sẵn Desktop AI (`py -3.12 Final_System/main.py`) nạp sẵn 1 video mẫu trong `Final_System/evaluation/videos/` để chạy demo phát hiện realtime.

---

## Kịch bản chi tiết theo 5 phân đoạn

### Cảnh 1: Đặt vấn đề thực tiễn tại HUIT (0:00 – 0:45)
- **Hình ảnh:** Chiếu ảnh [ThongBao.jpg](file:///t:/OneDrive/Backup/My_Document/GRADUATION_PROJECT_GITHUB_MANAGAMENT/Campus-Integrity-Monitor/docs/ThongBao.jpg) (Thông báo `1186/TB-DCT` của Phòng CTSV về kiểm tra đồng phục & thẻ sinh viên) + Slide tên đề tài.
- **Lời bình:** Nêu thực trạng kiểm tra thủ công tốn nhân lực, khó bao phủ giờ cao điểm và thiếu số liệu định lượng để phân công Đội Cờ Đỏ; giới thiệu mục tiêu và đối tượng sử dụng của **Campus Integrity Monitor**.

### Cảnh 2: Quy trình Khoa học Dữ liệu & Data-Centric AI (0:45 – 2:00)
- **Hình ảnh:** Chiếu 4 biểu đồ vừa xuất trong `data_science/outputs/`:
  1. `01_eda_resolution_brightness_shortcut.png` (chứng minh phát hiện lỗi dữ liệu độ phân giải 196 vs 1180 px và độ sáng).
  2. `02_eda_leakage_and_occlusion.png` (chứng minh lọc rò rỉ `148/88 → 0%` và bổ sung các tình huống che khuất áo khoác/balo).
  3. `03_model_progression_field_test.png` & `04_threshold_calibration_curve.png` (chỉ rõ bước nhảy `64.77% → 86.24%`, `Person-level 93.75%`, `ECE = 0.0803`, độ trễ `8.83 ms/crop`).
- **Lời bình:** Nhấn mạnh cách tiếp cận *Data-Centric AI* — không chỉ train lại model mà đi từ kiểm toán dữ liệu, đồng bộ vùng crop `shirt_focused` và hiệu chỉnh ngưỡng xác suất khớp với Temporal Voting.

### Cảnh 3: Demo Thu thập dữ liệu Realtime (Desktop AI → Web SSE) (2:00 – 3:10)
- **Hình ảnh:** Chia đôi màn hình hoặc chuyển cảnh mượt giữa **Desktop App** và trình duyệt Web (`/list-vipham`):
  - Bấm **Bắt đầu giám sát** trên Desktop với video sinh viên mẫu → chỉ rõ bounding box YOLO + trạng thái Temporal Voting đang hội tụ → sự kiện vi phạm được chốt và đẩy lên API (`[OK] Đã gửi lên API`).
  - Trên Web: Chuông thông báo rung, badge tăng +1, Toast nổi lên góc phải → mở chi tiết ảnh bằng chứng (Cloudflare R2) → nhấn mạnh **hệ thống không nhận diện khuôn mặt/MSSV** để bảo vệ quyền riêng tư.

### Cảnh 4: Demo Lõi Phân tích & Hỗ trợ Ra quyết định (`/phan-tich-dieu-phoi` + Báo cáo PDF AI) (3:10 – 4:45)
- **Hình ảnh:** Mở trang mới **Phân tích & điều phối** (`/phan-tich-dieu-phoi`) trên Web Portal:
  1. Chỉ **4 thẻ KPI** và **Ma trận Heatmap 2D** (`Khu vực × Giờ`, bấm chuyển qua `Thứ × Giờ`): chỉ vào ô màu đậm có chấm đỏ bất thường Z-score.
  2. Kéo **thanh trượt Nhân sự Đội Cờ Đỏ `K`** (VD từ `3` lên `5`, đổi `Ca sáng` / `Cả ngày`) để thấy biểu đồ và bảng đề xuất tự tính lại ngay lập tức bằng thuật toán tối ưu Submodular, hiển thị rõ **độ phủ kỳ vọng tăng `+X%` so với phân bổ đều**.
  3. Cuộn xuống phần **Rủi ro theo Khoa (`/ 100 SV`) & Sinh viên tái phạm (Pareto)**: giải thích vì sao chuẩn hóa trên 100 sinh viên công bằng hơn đếm thô, và giúp Cố vấn học tập tập trung đúng nhóm tái phạm.
  4. Bấm **Xuất Báo cáo PDF AI** → mở nhanh file PDF vừa tải xuống cho thấy kết quả phân tích & đề xuất điều phối đã nằm gọn trong văn bản hành chính.

### Cảnh 5: Đánh giá, Hạn chế & Hướng phát triển (4:45 – 5:30)
- **Hình ảnh:** Chiếu `05_dispatch_optimization_curve.png` và bảng tóm tắt Benchmark (`Final_System/evaluation/outputs/report/report.md`).
- **Lời bình:** Nêu trung thực 2 mặt:
  - *Hiệu quả:* Đủ quy trình KHDL từ dữ liệu thô → làm sạch → mô hình → tối ưu ra quyết định; sản phẩm chạy thực tế Desktop + API + Web + Cloud.
  - *Hạn chế & Phát triển:* Cỡ mẫu video thực địa còn nhỏ (8 video / 14 người, đã gắn Bootstrap 95% CI để minh bạch khoảng tin cậy), tốc độ chạy CPU thuần chưa đạt 15 FPS cho mọi luồng (hướng tới tối ưu ONNX Runtime / TensorRT ở thiết bị biên và thu thập dữ liệu log dài hạn toàn học kỳ để bổ sung dự báo chuỗi thời gian).
