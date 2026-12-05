# Tuyên Bố Trung Thực Học Thuật, Bản Quyền & Khai Báo Sử Dụng AI

Tài liệu khai báo minh bạch phục vụ **HUIT Data Science Challenge 2026** (Khoa Công nghệ Thông tin — Trường Đại học Công Thương TP.HCM).

---

## 1. Nguồn gốc đề tài & Đóng góp mới

Đề tài được **phát triển tiếp từ Khóa luận tốt nghiệp `Campus Integrity Monitor` (CNTT-KLCN097)** của nhóm, với các đóng góp mới theo hướng Khoa học Dữ liệu và Hỗ trợ Ra quyết định:

| Thành phần | Đã có ở KLCN gốc | Đóng góp mới bổ sung cho cuộc thi KHDL 2026 |
|---|---|---|
| **Dữ liệu & Mô hình CV** | Pipeline cơ bản YOLO + MobileNetV3 KD (`ver1`), chưa kiểm toán rò rỉ và che khuất. | Kiểm toán và làm sạch dữ liệu (`148/88 → 0%` rò rỉ clip, sửa Resolution/Crop Skew, tăng cường che khuất `occ_*`), nâng cấp lên `kd_student_ver3.pt` (Field Acc `64.77% → 86.24%`, Macro-F1 `0.629 → 0.838`, Person-level `93.75%`), hiệu chỉnh ngưỡng (`ECE = 0.0803`) và bổ sung Bootstrap 95% CI trong đánh giá pipeline. |
| **Suy luận chuỗi thời gian** | Temporal Voting cơ bản, dễ chốt sớm khi người bước vào khung hình. | Nâng cấp `ByteTrack`, kiểm chứng hội tụ đuôi (`Recent-Tail Convergence`), chấm điểm chọn ảnh bằng chứng đẹp nhất (`Best-Frame`) và chống trùng lặp đa tầng (`Spatial-Appearance ReID`). |
| **Phân tích & Hỗ trợ Ra quyết định** | Dashboard đếm tổng cơ bản theo ngày/giờ/khu vực và xuất báo cáo PDF Gemini. | Xây dựng tầng **Analytics & Prescriptive Dispatch Engine**: Ma trận điểm nóng 2D (`Khu vực × Giờ`, `Thứ × Giờ`) + phát hiện bất thường **Z-score**; Thuật toán **Marginal-Gain Greedy (Submodular)** tối ưu phân bổ $K$ nhân sự Đội Cờ Đỏ so với chia đều; Phân tích rủi ro chuẩn hóa `/ 100 SV` theo Khoa/Lớp & Pareto tái phạm; Tích hợp trực tiếp lên Web Portal & PDF AI. |

---

## 2. Bản quyền thư viện, mô hình nền & API bên thứ ba

| Thành phần | Nguồn / Tác giả | Giấy phép (License) | Phạm vi sử dụng trong đề tài |
|---|---|---|---|
| **Ultralytics YOLO** (`yolo26n.pt` / YOLOv8/11) | Ultralytics | AGPL-3.0 (nghiên cứu học thuật) | Phát hiện người, theo dõi đối tượng (`ByteTrack`) và phát hiện thẻ sinh viên; dùng cho mục đích nghiên cứu học thuật/phi thương mại tại cuộc thi. |
| **timm** (`ConvNeXt-Tiny`, `MobileNetV3-Large`) | Ross Wightman / HuggingFace | Apache-2.0 | Backbone pretrained ImageNet dùng cho Knowledge Distillation phân loại đồng phục. |
| **PyTorch / NumPy / Pandas / Matplotlib / SciPy / scikit-learn** | PyTorch Foundation, NumFOCUS | BSD / MIT | Huấn luyện, kiểm định thống kê, tạo biểu đồ EDA và tính toán tối ưu. |
| **FastAPI / Laravel / Chart.js / TailwindCSS** | Tiangolo, Taylor Otwell, Chart.js | MIT | Xây dựng API backend và cổng thông tin Web Portal cho Phòng CTSV. |
| **Google Gemini API** | Google | Thương mại / API Terms | Chỉ đóng vai trò tổng hợp văn bản hành chính tiếng Việt từ các số liệu thống kê & phương án điều phối **đã được tính toán chính xác từ SQL Server và mô hình tối ưu**, có cơ chế prompt rule chống tự suy diễn số liệu và fallback ngoại tuyến. |

---

## 3. Khai báo sử dụng công cụ AI hỗ trợ phát triển

- Nhóm có sử dụng trợ lý AI lập trình hỗ trợ rà soát mã nguồn, tối ưu hóa truy vấn SQL/giao diện Web, cấu trúc hóa unit test và biên tập tài liệu kỹ thuật.
- Mọi kiến trúc hệ thống, thuật toán phân tích/tối ưu, dữ liệu thực nghiệm, kết quả benchmark trên video thực địa và nội dung trình bày đều do các thành viên trong nhóm trực tiếp kiểm chứng, chạy thử nghiệm và chịu trách nhiệm về tính chính xác, trung thực học thuật.
