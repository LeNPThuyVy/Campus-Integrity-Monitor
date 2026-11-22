# Hướng dẫn Quay Video Bổ Sung tại Nhà (Chống Lệch Domain & Bias Nền)

Mục tiêu: Thu thập khoảng **1.500–2.500 crop chất lượng cao** trong 20–30 phút quay, tập trung vào các tình huống thực tế hay bị nhận nhầm ở cả 2 chiều (`Uniform → Non_Uniform` và `Non_Uniform → Uniform`).

> [!IMPORTANT]
> **QUY TẮC SỐ 1 — ĐỐI XỨNG BỐI CẢNH (BẮT BUỘC):**
> Ở **mỗi góc máy / căn phòng / điều kiện ánh sáng** mà bạn quay `Uniform`, bạn **PHẢI** quay thêm `Non_Uniform` ở **chính vị trí, góc máy và ánh sáng đó**.
> Nếu chỉ quay `Uniform` ở nhà còn `Non_Uniform` lấy từ ảnh trường cũ, model sẽ học nhầm *"tường nhà = Uniform"* và hỏng hoàn toàn khi ra trường!

---

## 1. Danh sách trang phục cần quay (Ưu tiên đúng các ca hay lỗi)

### A. Lớp `Uniform` (Đặt video vào `train_final_version/videos_raw/Uniform/`)
Cần quay đủ **cả 2 loại đồng phục HUIT**:
1. **Áo polo xanh nhạt HUIT**:
   - Đeo thẻ sinh viên **VÀ** không đeo thẻ (rất quan trọng để model không phụ thuộc dây đeo thẻ).
   - Đi thẳng vào camera, đi chéo 45°, đi ngang 90°, quay lưng đi ra xa.
   - Đứng gần (bị cắt mép dưới khung hình) và đi ở tầm trung/xa.
2. **Áo sơ mi trắng đồng phục HUIT** (viền cổ xanh dương + logo HUIT):
   - Tập dataset cũ phần `val` bị thiếu hoàn toàn loại áo này! Cần quay đủ các góc giống mục (1), có và không có thẻ sinh viên.
3. **Nhóm BỊ CHE KHUẤT nhưng VẪN LÀ `Uniform`** *(đặt tên file bắt đầu bằng `occ_`)*:
   - `occ_jacket_*.mp4`: Mặc áo đồng phục HUIT bên trong + **áo khoác MỞ KHÓA** (thấy rõ cổ áo và dải áo đồng phục ở giữa ngực).
   - `occ_backpack_*.mp4`: Đeo **balo / túi đeo chéo** che một phần vai, ngực hoặc che đúng vùng logo HUIT.
   - `occ_carry_*.mp4`: Ôm sách/vở/laptop trước ngực, khoanh tay hoặc đi hơi nghiêng bị che một phần thân áo.

### B. Lớp `Non_Uniform` — **HARD NEGATIVES (Đặt video vào `train_final_version/videos_raw/Non_Uniform/`)**
Đây là nhóm quyết định việc sửa lỗi **"mặc sai đồng phục lại báo đúng"**:
1. **Áo thun/polo xanh dương nhạt trơn hoặc màu tương tự đồng phục** (KHÔNG có logo/viền cổ HUIT) — quay cả lúc không đeo thẻ và **lúc ĐEO DÂY THẺ**!
2. **Áo sơ mi trắng thường / áo thun trắng** (KHÔNG có viền cổ xanh + logo HUIT) — quay cả lúc **ĐEO DÂY THẺ** và không đeo thẻ!
3. **Áo thun đen / tối màu ĐEO DÂY THẺ** (lỗi thực tế đã đo được: `ver1` báo nhầm `Uniform 0.99`!).
4. **Nhóm BỊ CHE KHUẤT là `Non_Uniform` — BẮT BUỘC ĐỐI XỨNG** *(đặt tên file bắt đầu bằng `occ_`)*:
   - `occ_jacket_closed_*.mp4`: **Áo khoác / hoodie KÉO KHÓA KÍN** (che hết thân áo trong, dù bên trong mặc gì cũng tính `Non_Uniform` vì camera không xác nhận được đồng phục). Quay nhiều màu áo khoác (đen, xám, xanh navy, be/kaki).
   - `occ_jacket_open_*.mp4`: Mặc **áo thường (đặc biệt áo xanh nhạt/trắng trơn/đen)** + **chính chiếc áo khoác MỞ KHÓA** ở mục A3 *(cực kỳ quan trọng để model không học đường tắt "thấy 2 vạt áo khoác = Uniform")*.
   - `occ_backpack_*.mp4`: Áo thường (xanh nhạt/trắng trơn/tối màu) + **đeo chính chiếc balo / túi đeo chéo** ở mục A3.
   - `occ_carry_*.mp4`: Áo thường + ôm sách/vở/khoanh tay trước ngực.
5. Áo thường nhiều màu/họa tiết (kẻ sọc, caro, in chữ).

---

## 1b. Quy ước đặt tên file để tự động gắn nhãn lát cắt Che khuất (`occlusion_tag`)

| Tiền tố tên file video | Nhãn `occlusion_tag` tự động | Ví dụ |
|---|---|---|
| `occ_jacket_*` | `occ_jacket` | `occ_jacket_open_polo_01.mp4`, `occ_jacket_closed_black_01.mp4` |
| `occ_backpack_*` (hoặc `occ_balo_*`) | `occ_backpack` | `occ_backpack_white_huit_01.mp4`, `occ_backpack_plainblue_01.mp4` |
| `occ_carry_*` (hoặc `occ_book_*`) | `occ_carry` | `occ_carry_books_polo_01.mp4` |
| Không có `occ_` | `clean` | `polo_front_light_01.mp4` |

> Script `01_extract_crops.py` và `03_build_dataset.py` sẽ tự đọc tiền tố này để chia đều ca che khuất vào cả `train` lẫn `val`, đồng thời báo cáo riêng độ chính xác của nhóm `clean` vs `occluded`.

---

## 2. Góc máy, khoảng cách & ánh sáng nên giả lập giống Camera Trường

- **Góc camera**: Đặt điện thoại ở vị trí **cao hơn đầu một chút (~2.0–2.4m) hướng xuống 15–30°** (giống CCTV hành lang/cổng) cho ~60% số video, và ngang ngực cho ~40% còn lại.
- **Khoảng cách**: Đứng/đi lại sao cho chiều cao người chiếm khoảng **30%–85%** chiều cao khung hình (`MIN_PERSON_HEIGHT_RATIO=0.25`, `MAX_PERSON_HEIGHT_RATIO=0.85`). Quay thêm 1–2 clip đứng gần sát camera (bị cắt từ đùi/hông trở xuống).
- **Ánh sáng**:
  - Đèn phòng bình thường.
  - Phòng hơi tối / tắt bớt 1 đèn.
  - Đứng ngược sáng nhẹ (gần cửa sổ/ban công ban ngày).
- **Thời lượng gợi ý**: Mỗi clip **20–40 giây**, đi lại tự nhiên, xoay người nhẹ các hướng. Tổng cộng khoảng **10–14 clip `Uniform`** + **12–16 clip `Non_Uniform`** là rất đẹp.

> [!CAUTION]
> **Tránh người khác mặc khác loại áo đi lọt vào khung hình!** Nếu lỡ có người nhà mặc đồ thường đi ngang qua trong video `Uniform`, hãy nhớ lọc bỏ hoặc đổi nhãn họ ở bước `02_prelabel_review.py` (mục `conflicts/`).
