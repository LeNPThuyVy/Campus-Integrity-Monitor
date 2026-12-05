# Data Provenance & Governance Card — Campus Integrity Monitor (CIM)

Tài liệu minh bạch nguồn gốc, quy trình làm sạch, kiểm toán rò rỉ và đạo đức dữ liệu cho **HUIT Data Science Challenge 2026**.

---

## 1. Bảng kê nguồn dữ liệu

| Tầng dữ liệu | Tên / Đường dẫn | Quy mô | Nguồn gốc thu thập | Mục đích sử dụng |
|---|---|---|---|---|
| **Tầng 1A — Ảnh đồng phục chuẩn hóa** | `train_final_version/dataset_v1/` (`curated_legacy` + `extracted_new`) | **2.913 ảnh** (`curated_legacy`: 2.703; `extracted_new`: 210+ crop từ 11 video quay bổ sung) | Tự thu thập/quay thực tế trong khuôn viên trường và bối cảnh mô phỏng che khuất (`occ_jacket`, `occ_backpack`, `occ_carry`) kết hợp tập ảnh dự án trước đã được lọc sạch qua `01b_curate_legacy.py` (loại CSV rác, ảnh stock, ảnh `< 56px`, khử trùng dHash). | Huấn luyện & kiểm thử Teacher (`ConvNeXt-Tiny`) → Knowledge Distillation Student (`MobileNetV3-Large`) phân loại `Uniform` / `Non_Uniform`. |
| **Tầng 1B — Dữ liệu phát hiện thẻ sinh viên** | `Training/YOLO_Detect_card_1023.zip` & `Train_YOLO_Detect_Card.ipynb` | Tập ảnh gán nhãn bounding box thẻ sinh viên | Thu thập và gán nhãn thủ công thẻ sinh viên HUIT phục vụ bài toán phát hiện vật thể (Object Detection). | Huấn luyện mô hình YOLO phát hiện thẻ sinh viên trên nửa thân trên. |
| **Tầng 1C — Video kiểm thử thực địa độc lập (Held-out)** | `Final_System/evaluation/videos/` (`ngoai_troi/`, `trong_nha/`) | **8 video** (4 ngoài trời, 4 trong nhà; tổng 1,6 phút; 35 track / 14 người đánh giá + 298 crop kiểm định `field_test`) | Video thực tế tại trường, tách biệt hoàn toàn (held-out) khỏi tập huấn luyện và hard-sample mining. | Đánh giá độ chính xác từng model, hiệu chỉnh ngưỡng `CLASSIFY_CONF = 0.55`, đánh giá end-to-end theo từng người và ablation study. |
| **Tầng 2 — Dữ liệu sự kiện vi phạm có cấu trúc** | SQL Server (`PHAT_HIEN_VIPHAM`, `CT_VIPHAM`, `KHU_VUC`, `CAMERA`, `KHOA`, `NGANH`, `LOP`, `SINHVIEN`, `HOCKY`) + bộ dữ liệu mô phỏng chuẩn HUIT (`data_science/seed_competition_data.py`, `demo_web/competition_3000/`) | **3.205 SV** (gồm 205 SV nền + **3.000 SV** mô phỏng chuẩn mã HUIT 10 số `20MMYYSSSS` across 10 Khoa / 23 Ngành / 92 lớp mới) và **672 biên bản vi phạm** học kỳ 1 `2026-2027` (`07/09/2026 – 05/12/2026`) | Danh mục Khoa/Ngành và định dạng MSSV/Mã lớp được đối chiếu từ biểu mẫu điểm danh HUIT (`Data_sv/`); dữ liệu 3.000 SV và 672 biên bản là **dữ liệu mô phỏng hiệu chuẩn (`seed=42`, gắn nhãn `Dữ liệu mô phỏng dự thi HUIT DSC 2026`)** phục vụ kiểm thử các mô hình phân tích, heatmap và tối ưu điều phối; log phát hiện realtime do Desktop AI đẩy lên qua API. | Trực quan hóa Heatmap 2D (`Khu vực × Giờ`, `Thứ × Giờ`), phát hiện bất thường Z-score, phân tích rủi ro Khoa/Lớp `/ 100 SV`, Pareto tái phạm & tối ưu phân bổ Đội Cờ Đỏ. |

---

## 2. Kiểm toán chất lượng & chống rò rỉ dữ liệu (Data Audit)

1. **Khắc phục Data Leakage:** Tập cũ `Dataset_train_uniform_final` bị rò rỉ `train ∩ val = 148` nhóm và `train ∩ test = 88` nhóm do chia ngẫu nhiên trên các frame cùng một clip. Quy trình mới dùng **Group Stratified Split** theo `clip_group` và `occlusion_tag`, đưa tỷ lệ rò rỉ giữa `train / val / test` về **0%**.
2. **Khắc phục Resolution & Source Shortcut:** Tập cũ có chênh lệch độ phân giải trung vị quá lớn (`Non_Uniform = 196 px` vs `Uniform = 1.180 px`). Quy trình mới chuẩn hóa kích thước đầu vào (`resize_max_dim = 1280` khi đọc video, hạ trần `max_side = 448 px` cho ảnh crop) và dùng chung `BrightnessNormalizer`.
3. **Đồng bộ Train/Serve Crop Skew:** Cố định vùng cắt `shirt_focused` (`0.14..0.60`, truncated `0.22..0.92`) cho cả huấn luyện và suy luận production, giữ trọn cổ áo/logo HUIT và loại bỏ vùng mặt/quần gây nhiễu.

---

## 3. Quyền riêng tư & Đạo đức dữ liệu (Privacy-by-Design)

- **Không nhận diện khuôn mặt / sinh trắc học:** Pipeline AI chỉ phát hiện người, cắt vùng thân áo (`shirt_focused`) để phân loại đồng phục và tìm thẻ; bảng `PHAT_HIEN_VIPHAM` tuyệt đối không chứa `MA_SV` hay `HOTEN`.
- **Không tự động xử phạt:** Hệ thống chỉ cung cấp cảnh báo và gợi ý điều phối. Việc đối chiếu danh tính và xử lý điểm rèn luyện (nếu có) do cán bộ Phòng CTSV / Đội Cờ Đỏ thực hiện trực tiếp ngoài thực địa.
- **Lưu trữ giới hạn thời gian:** Ảnh bằng chứng trên Cloudflare R2 / lưu trữ cục bộ tự động hết hạn và bị dọn sau **30 ngày** (`THOI_GIAN_HET_HAN`), chỉ giữ lại dữ liệu thống kê ẩn danh để phục vụ phân tích lâu dài.
