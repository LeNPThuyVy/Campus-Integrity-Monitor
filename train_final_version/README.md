# Pipeline Cải Tiến Model Đồng Phục (`train_final_version/`)

Quy trình 48h (trích xuất local CPU → huấn luyện GPU trên Google Colab → Hard Sample Mining → hiệu chỉnh ngưỡng & đánh giá trên tập video trường giữ riêng).

> [!IMPORTANT]
> **Không chạm vào `Final_System/evaluation/videos/`** khi huấn luyện hay mining — đây là tập kiểm thử thực tế giữ riêng (*held-out campus field test*) để đánh giá trung thực trước và sau cải tiến.

---

## Cấu trúc thư mục

| File | Vai trò | Chạy ở đâu |
|---|---|---|
| `crop_utils.py` | Chuẩn hóa khung hình, crop đồng phục (`shirt_focused` vs `prod_legacy`), dHash chống trùng | Local / Colab |
| `00_diagnose.py` | Chẩn đoán lỗi model hiện tại, kiểm tra rò rỉ/skew của `Dataset_train_uniform_final` | Local |
| `01_extract_crops.py` | Trích crop từ video mới (`videos_raw/`) theo đúng pipeline thật | Local |
| `01b_curate_legacy.py` | Lọc sạch, khử trùng lặp & đồng bộ vùng crop cho tập dữ liệu cũ | Local |
| `02_prelabel_review.py` | Chạy pre-label bằng `ver1`/`ver2`, gom ca nghi sai/mơ hồ để duyệt nhanh bằng mắt | Local |
| `03_build_dataset.py` | Gộp dữ liệu, chia `train`/`val`/`home_test` theo **clip/video** (0% leak) & đóng gói `.zip` | Local |
| `04_train_colab.ipynb` | Huấn luyện Teacher ConvNeXt-Tiny + KD Student MobileNetV3 (AMP, balanced sampler, OOF mining) | **Google Colab** |
| `05_mine_hard_samples.py` | Lọc nhãn nhiễu (confident learning) & trích/tăng trọng số hard samples cho Vòng 2 | Local |
| `06_eval_calibrate.py` | Hiệu chỉnh Temperature + `CLASSIFY_CONF`, đánh giá crop-level & pipeline-level trên `field_test` | Local |
| `07_export.py` | Xuất `kd_student_ver3.pt` + metadata; chỉ cập nhật `ai/config.py` khi truyền `--apply-config` | Local |
| `FILMING_GUIDE.md` | Hướng dẫn quay video bổ sung tại nhà tránh bias nền | Tham khảo |

---

## Lệnh chạy nhanh theo từng bước (Windows PowerShell, dùng `py -3.12`)

```powershell
# 0. Chẩn đoán hiện trạng (smoke test trước với --smoke)
py -3.12 train_final_version/00_diagnose.py --smoke
py -3.12 train_final_version/00_diagnose.py

# 1. Quay video theo FILMING_GUIDE.md -> bỏ vào train_final_version/videos_raw/{Uniform,Non_Uniform}/
# Trích xuất crop mới (preset mặc định: shirt_focused = 0.14..0.60, không cắt cổ áo & loại bỏ phần quần)
py -3.12 train_final_version/01_extract_crops.py --smoke
py -3.12 train_final_version/01_extract_crops.py

# 1b. Lọc & đồng bộ tập dữ liệu cũ (bỏ file CSV/stock/siêu mờ, khử trùng dHash, cắt gọn vùng áo)
py -3.12 train_final_version/01b_curate_legacy.py --smoke
py -3.12 train_final_version/01b_curate_legacy.py

# 2. Pre-label & kiểm tra ca nghi ngờ sai nhãn / người đi ngang background
py -3.12 train_final_version/02_prelabel_review.py
# -> Mở train_final_version/review_queue/ (đặc biệt folder 01_CHECK_CONFLICTS_AND_UNCERTAIN/)
# -> Kéo ảnh sai lớp sang thư mục đúng hoặc xóa ảnh rác/người nền, sau đó chạy bước 3

# 3. Chia train/val/home_test theo nhóm clip & đóng gói dataset_v1.zip
py -3.12 train_final_version/03_build_dataset.py --version v1

# 4. Upload dataset_v1.zip + 04_train_colab.ipynb lên Google Colab -> Run Round 1
# -> Tải runs_v1.zip (gồm kd_student_best.pt + predictions_for_mining.csv) về giải nén vào train_final_version/runs/v1/

# 5. Hard sample mining (lọc nhãn nhiễu + nâng trọng số ca khó + trích thêm frame lân cận từ video dev)
py -3.12 train_final_version/05_mine_hard_samples.py --predictions train_final_version/runs/v1/predictions_for_mining.csv
# -> Kiểm tra nhanh train_final_version/mining_review/01_suspect_mislabeled/ (nếu có nhãn sai thì sửa/xóa)
# -> Tạo dataset_v2.zip để train Vòng 2 trên Colab:
py -3.12 train_final_version/05_mine_hard_samples.py --predictions train_final_version/runs/v1/predictions_for_mining.csv --build-v2

# 6. Sau Vòng 2 trên Colab -> giải nén runs_v2.zip vào train_final_version/runs/v2/
# Đánh giá & hiệu chỉnh ngưỡng trên held-out campus field_test (+ tách lát clean vs occluded trên home_test nếu có)
py -3.12 train_final_version/06_eval_calibrate.py --ckpt train_final_version/runs/v2/kd_student_best.pt --val-probs train_final_version/runs/v2/val_logits.csv --home-test-dir train_final_version/data/dataset_v2

# 7. Khi bạn đã duyệt kết quả: đóng gói vào Final_System/models/kd_student_ver3.pt
py -3.12 train_final_version/07_export.py --ckpt train_final_version/runs/v2/kd_student_best.pt --meta train_final_version/reports/calibration_report.json
# (Thêm --apply-config nếu muốn tự động cập nhật CLASSIFY_UNIFORM_PATH, CLASSIFY_CONF và UNIFORM_CROP_* trong ai/config.py)
```
