# Tóm Tắt Kết Quả EDA & Định Lượng KHDL (Seed = 42)

- Tổng ảnh `curated_legacy`: **2703** | Tổng ảnh `extracted_new`: **211** | Tổng cộng: **2914**
- Chiều cao trung vị sau chuẩn hóa: `Non_Uniform = 128.5 px`, `Uniform = 448.0 px` (đã loại bỏ shortcut độ phân giải `196 vs 1180 px`).
- Độ sáng trung vị sau chuẩn hóa: `Non_Uniform = 106.8`, `Uniform = 147.5`.
- Rò rỉ clip: trước làm sạch `train ∩ val = 148`, `train ∩ test = 88` → sau chuẩn hóa `0%`.
- Phân bố che khuất (`extracted_new`): `{'clean': 136, 'occ_other': 75}`.

## Bảng so sánh thuật toán tối ưu phân bổ Đội Cờ Đỏ vs Chia đều (α = 0.65)

| Nhân sự (K) | Độ phủ Tối ưu (%) | Độ phủ Chia đều (%) | Chênh lệch (+ điểm %) |
|---:|---:|---:|---:|
| 1 | 26.0% | 13.0% | +13.0 |
| 2 | 42.2% | 26.0% | +16.2 |
| 3 | 53.6% | 39.0% | +14.6 |
| 4 | 62.7% | 52.0% | +10.7 |
| 5 | 69.2% | 65.0% | +4.2 |
| 6 | 74.9% | 69.5% | +5.4 |
| 7 | 79.8% | 74.1% | +5.7 |
| 8 | 83.8% | 78.6% | +5.1 |
| 9 | 87.0% | 83.2% | +3.8 |
| 10 | 89.2% | 87.8% | +1.5 |
