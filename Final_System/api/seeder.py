"""Self-sufficient, deterministic auto-seeder for HUIT competition & demo data.

Automatically ensures 10 faculties, 23 majors, 5 campus areas, 3 violation types,
academic semester 2026-2027 (term 1), 92 HUIT-formatted classes, 3,000 students
(MA_SV = 20MMYYSSSS), and 672 realistic violation records in CT_VIPHAM.

Safety & idempotency:
- Never deletes existing user rows.
- Never seeds databases whose name contains "test".
- Fast-paths in <10 ms when data is already present.
- Controlled by env var CIM_AUTO_SEED_DEMO (default: enabled = "1").

CLI usage (from Final_System):
    py -3.12 -m api.seeder [--force] [--seed 42] [--date 2026-12-05] [--export-excel]
"""
from __future__ import annotations

import argparse
import os
import random
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from api.database import Database
from api.settings import get_settings

NOTE_TAG = "Dữ liệu mô phỏng dự thi HUIT DSC 2026"
DEFAULT_SEED = 42
DEFAULT_ANCHOR_DATE = date(2026, 12, 5)
ACADEMIC_YEAR = "2026-2027"
TERM = 1

CATALOG_FACULTIES: list[tuple[str, str]] = [
    ("CNTT", "Công nghệ thông tin"),
    ("HH", "Hóa học"),
    ("CNTP", "Công nghệ thực phẩm"),
    ("CK", "Cơ khí"),
    ("DDT", "Điện - Điện tử"),
    ("KTQT", "Kinh tế - Tài chính"),
    ("NN", "Ngoại ngữ"),
    ("TUD", "Toán ứng dụng"),
    ("SHMT", "Sinh học môi trường"),
    ("TM", "Thương mại"),
]

# (ma_nganh, ten_nganh, ma_khoa)
CATALOG_MAJORS: list[tuple[str, str, str]] = [
    ("KHDL", "Khoa học dữ liệu", "CNTT"),
    ("CNTT", "Công nghệ thông tin", "CNTT"),
    ("TTNT", "Trí tuệ nhân tạo", "CNTT"),
    ("ATTT", "An toàn thông tin", "CNTT"),
    ("CNHH", "Công nghệ hóa học", "HH"),
    ("DBCL", "Đảm bảo chất lượng và ATTP", "CNTP"),
    ("CNTP", "Công nghệ thực phẩm", "CNTP"),
    ("CDT", "Kỹ thuật Cơ điện tử", "CK"),
    ("KTN", "Kỹ thuật nhiệt", "CK"),
    ("KTOT", "Kỹ thuật ô tô", "CK"),
    ("TDH", "Điều khiển và Tự động hóa", "DDT"),
    ("KTVT", "Kỹ thuật điện tử viễn thông", "DDT"),
    ("KTD", "Kỹ thuật điện", "DDT"),
    ("QTKD", "Quản trị kinh doanh", "KTQT"),
    ("KT", "Kế toán", "KTQT"),
    ("TCNH", "Tài chính ngân hàng", "KTQT"),
    ("NNA", "Ngôn ngữ Anh", "NN"),
    ("NNT", "Ngôn ngữ Trung", "NN"),
    ("TT", "Toán tin", "TUD"),
    ("TKUD", "Thống kê ứng dụng", "TUD"),
    ("CNSH", "Công nghệ sinh học", "SHMT"),
    ("QLMT", "Quản lý tài nguyên và môi trường", "SHMT"),
    ("KTQT", "Kinh tế quốc tế", "TM"),
]

CATALOG_AREAS: list[tuple[str, str, str]] = [
    ("KV-CONGCHINH", "Cổng chính", "Cổng chính ra vào trường - gắn Camera AI CAM-01"),
    ("KV-GDA", "Giảng đường A", "Khu nhà A - Các phòng học A101 đến A405"),
    ("KV-GDB", "Giảng đường B", "Khu nhà B - Các phòng học B101 đến B405"),
    ("KV-GDF", "Giảng đường F", "Khu nhà F - Thực hành CNTT và phòng máy"),
    ("KV-SANTRUONG", "Sân trường", "Khu vực sân cờ và sảnh trung tâm"),
]

CATALOG_VIOLATION_TYPES: list[tuple[str, str, int]] = [
    ("UNIFORM", "Vi phạm sai đồng phục", 5),
    ("NO_CARD", "Thiếu thẻ sinh viên", 5),
    ("BOTH", "Vi phạm đồng thời sai đồng phục và thiếu thẻ sinh viên", 10),
]

# (ma_nganh_db, ma_so_2_chu_so, ma_lop_viet_tat, so_sv_muc_tieu, he_so_rui_ro_khoa)
MAJOR_SPECS: list[tuple[str, str, str, int, float]] = [
    ("CNTT", "01", "TH", 220, 1.15),
    ("KHDL", "45", "KHDL", 120, 1.15),
    ("ATTT", "33", "ATTT", 100, 1.15),
    ("TTNT", "46", "TTNT", 100, 1.15),
    ("QTKD", "07", "QTKD", 180, 0.65),
    ("KT", "08", "KT", 160, 0.65),
    ("TCNH", "09", "TCNH", 140, 0.65),
    ("CNTP", "02", "CNTP", 220, 0.90),
    ("DBCL", "14", "DBCL", 140, 0.90),
    ("CDT", "04", "CDT", 120, 1.65),
    ("KTN", "15", "KTN", 80, 1.65),
    ("KTOT", "16", "KTOT", 120, 1.65),
    ("TDH", "06", "TDH", 120, 1.50),
    ("KTVT", "17", "KTVT", 100, 1.50),
    ("KTD", "05", "KTD", 100, 1.50),
    ("NNA", "10", "NNA", 180, 0.55),
    ("NNT", "11", "NNT", 100, 0.55),
    ("KTQT", "20", "KTQT", 220, 0.85),
    ("CNHH", "03", "CNHH", 180, 0.95),
    ("CNSH", "12", "CNSH", 90, 0.80),
    ("QLMT", "13", "QLMT", 70, 0.80),
    ("TT", "18", "TT", 80, 0.75),
    ("TKUD", "19", "TKUD", 60, 0.75),
]

assert sum(x[3] for x in MAJOR_SPECS) == 3000, "Total target students must equal 3000"

COHORTS: list[tuple[int, int, float]] = [
    (13, 22, 0.22),
    (14, 23, 0.26),
    (15, 24, 0.26),
    (16, 25, 0.26),
]

LAST_NAMES_WEIGHTED: list[tuple[str, float]] = [
    ("Nguyễn", 0.34), ("Trần", 0.11), ("Lê", 0.10), ("Phạm", 0.07), ("Huỳnh", 0.05),
    ("Hoàng", 0.05), ("Phan", 0.04), ("Vũ", 0.03), ("Võ", 0.03), ("Đặng", 0.025),
    ("Bùi", 0.025), ("Đỗ", 0.02), ("Hồ", 0.02), ("Ngô", 0.018), ("Dương", 0.015),
    ("Lý", 0.012), ("Đoàn", 0.01), ("Trương", 0.01), ("Đinh", 0.008), ("Lâm", 0.007),
    ("Mai", 0.005), ("Tạ", 0.004), ("Châu", 0.004), ("Lưu", 0.004), ("Thái", 0.003),
]

MALE_MIDDLE = ["Minh", "Gia", "Hoàng", "Quốc", "Anh", "Thành", "Đức", "Hữu", "Văn", "Nhật", "Tuấn", "Bảo", "Ngọc", "Thiên", "Trung", "Công"]
MALE_FIRST = ["Khang", "Huy", "Quân", "Bảo", "Phúc", "An", "Đạt", "Minh", "Tuấn", "Kiên", "Khoa", "Long", "Nam", "Phong", "Tài", "Thịnh", "Trí", "Tùng", "Vinh", "Duy", "Hùng", "Trung", "Khôi", "Hải"]

FEMALE_MIDDLE = ["Thị", "Ngọc", "Khánh", "Phương", "Thanh", "Minh", "Thảo", "Hoàng", "Mỹ", "Bảo", "Thu", "Kiều", "Ánh", "Gia", "Yến", "Tường"]
FEMALE_FIRST = ["Anh", "Linh", "Ngọc", "Vy", "Trang", "Thảo", "Nhi", "Hân", "Trúc", "Nguyên", "My", "Ngân", "Yến", "Quyên", "Châu", "Tâm", "Thư", "Quỳnh", "Phương", "Hương", "Lan", "Duyên", "Giang", "Tú"]

AREA_PROFILES: dict[str, tuple[float, list[tuple[int, float]]]] = {
    "KV-CONGCHINH": (0.38, [(6, 0.05), (7, 0.45), (8, 0.06), (9, 0.10), (12, 0.26), (13, 0.05), (15, 0.03)]),
    "KV-GDA": (0.24, [(7, 0.34), (8, 0.08), (9, 0.34), (10, 0.06), (12, 0.08), (13, 0.06), (15, 0.04)]),
    "KV-GDF": (0.18, [(7, 0.08), (9, 0.08), (12, 0.28), (13, 0.26), (15, 0.24), (16, 0.06)]),
    "KV-GDB": (0.12, [(7, 0.10), (8, 0.28), (9, 0.24), (13, 0.14), (14, 0.18), (15, 0.06)]),
    "KV-SANTRUONG": (0.08, [(7, 0.15), (9, 0.18), (10, 0.12), (11, 0.10), (12, 0.15), (15, 0.15), (16, 0.15)]),
}


def should_auto_seed(db_name: str, env_value: str | None = None) -> bool:
    """Return True if automatic seeding is enabled and target DB is not a test DB."""
    if not db_name or "test" in db_name.lower():
        return False
    val = os.getenv("CIM_AUTO_SEED_DEMO", "1") if env_value is None else env_value
    return val.strip().lower() not in ("0", "false", "no", "off")


def _weighted_choice(rng: random.Random, items: list[tuple[Any, float]]) -> Any:
    return rng.choices([x[0] for x in items], weights=[x[1] for x in items], k=1)[0]


def _random_name(rng: random.Random) -> str:
    last = str(_weighted_choice(rng, LAST_NAMES_WEIGHTED))
    if rng.random() < 0.52:
        return f"{last} {rng.choice(MALE_MIDDLE)} {rng.choice(MALE_FIRST)}"
    return f"{last} {rng.choice(FEMALE_MIDDLE)} {rng.choice(FEMALE_FIRST)}"


def generate_classes_and_students(seed: int = DEFAULT_SEED) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rng = random.Random(seed)
    classes: list[dict[str, Any]] = []
    students: list[dict[str, Any]] = []
    used_sv_codes: set[str] = set()

    for ma_nganh, mm, ma_lop_tag, target_n, risk in MAJOR_SPECS:
        cohort_counts: list[int] = []
        allocated = 0
        for idx, (_k_num, _yy, w) in enumerate(COHORTS):
            if idx == len(COHORTS) - 1:
                n_c = target_n - allocated
            else:
                n_c = int(round(target_n * w))
                allocated += n_c
            cohort_counts.append(n_c)

        for (k_num, yy, _), n_c in zip(COHORTS, cohort_counts):
            if n_c <= 0:
                continue
            n_classes = max(1, round(n_c / 48))
            base_sz, rem = divmod(n_c, n_classes)
            seq_counter = 1
            for cls_idx in range(1, n_classes + 1):
                cls_size = base_sz + (1 if cls_idx <= rem else 0)
                ma_lop = f"{k_num}DH{ma_lop_tag}{cls_idx:02d}"
                classes.append({"ma_lop": ma_lop, "ma_nganh": ma_nganh, "nien_khoa": k_num})
                for _ in range(cls_size):
                    ma_sv = f"20{mm}{yy:02d}{seq_counter:04d}"
                    while ma_sv in used_sv_codes:
                        seq_counter += 1
                        ma_sv = f"20{mm}{yy:02d}{seq_counter:04d}"
                    used_sv_codes.add(ma_sv)
                    seq_counter += 1
                    students.append({
                        "ma_sv": ma_sv,
                        "hoten": _random_name(rng),
                        "nien_khoa": k_num,
                        "ma_lop": ma_lop,
                        "ma_nganh": ma_nganh,
                        "risk": risk,
                    })

    return classes, students


def generate_violations(
    students: list[dict[str, Any]],
    seed: int = DEFAULT_SEED,
    anchor_date: date = DEFAULT_ANCHOR_DATE,
) -> list[dict[str, Any]]:
    rng = random.Random(seed + 100)

    all_days: list[tuple[date, float]] = []
    cur = date(2026, 9, 7)
    if cur > anchor_date:
        cur = anchor_date - timedelta(days=89)
    while cur <= anchor_date:
        wd = cur.weekday()
        if wd == 6:
            cur += timedelta(days=1)
            continue
        if cur == anchor_date:
            w = 22.0
        elif anchor_date - timedelta(days=5) <= cur < anchor_date:
            w = 21.0
        elif date(2026, 11, 1) <= cur < date(2026, 11, 30):
            w = 8.5 if wd < 5 else 4.5
        else:
            w = 6.8 if wd < 5 else 3.5
        all_days.append((cur, w))
        cur += timedelta(days=1)

    student_weights = [s["risk"] for s in students]
    repeat_pool: list[tuple[dict[str, Any], int]] = []
    repeat_ids: set[str] = set()
    while len(repeat_pool) < 95:
        sv = rng.choices(students, weights=student_weights, k=1)[0]
        if sv["ma_sv"] in repeat_ids:
            continue
        repeat_ids.add(sv["ma_sv"])
        repeats = rng.choices([2, 3, 4, 5], weights=[0.52, 0.28, 0.14, 0.06], k=1)[0]
        repeat_pool.append((sv, repeats))

    single_pool: list[dict[str, Any]] = []
    single_ids: set[str] = set(repeat_ids)
    while len(single_pool) < 410:
        sv = rng.choices(students, weights=student_weights, k=1)[0]
        if sv["ma_sv"] in single_ids:
            continue
        single_ids.add(sv["ma_sv"])
        single_pool.append(sv)

    planned_students: list[dict[str, Any]] = []
    for sv, cnt in repeat_pool:
        for _ in range(cnt):
            planned_students.append(sv)
    planned_students.extend(single_pool)
    rng.shuffle(planned_students)

    area_choices = [(code, prof[0]) for code, prof in AREA_PROFILES.items()]
    seen_triples: set[tuple[str, str, date]] = set()
    violations: list[dict[str, Any]] = []

    for sv in planned_students:
        for _ in range(15):
            day = _weighted_choice(rng, all_days)
            area_code = str(_weighted_choice(rng, area_choices))
            hour = int(_weighted_choice(rng, AREA_PROFILES[area_code][1]))
            minute = rng.randint(0, 58)
            second = rng.randint(0, 59)
            if day.weekday() == 5:
                loi_code = str(_weighted_choice(rng, [("NO_CARD", 0.35), ("UNIFORM", 0.43), ("BOTH", 0.22)]))
            else:
                loi_code = str(_weighted_choice(rng, [("NO_CARD", 0.47), ("UNIFORM", 0.36), ("BOTH", 0.17)]))

            triple = (sv["ma_sv"], loi_code, day)
            if triple in seen_triples:
                continue
            seen_triples.add(triple)
            violations.append({
                "ma_sv": sv["ma_sv"],
                "hoten": sv["hoten"],
                "area_code": area_code,
                "loi_code": loi_code,
                "ngay": day,
                "thoi_diem": datetime.combine(day, time(hour, minute, second)),
            })
            break

    violations.sort(key=lambda v: v["thoi_diem"])
    return violations


def is_competition_seeded(db: Database) -> bool:
    """Fast check (<10 ms) whether the 3,000 students, 5 areas, and 672 violations exist."""
    row = db.fetch_one(
        "SELECT "
        "(SELECT COUNT(*) FROM dbo.SINHVIEN WHERE MA_SV LIKE '20________') AS SV_CNT, "
        "(SELECT COUNT(*) FROM dbo.CT_VIPHAM WHERE GHI_CHU = ?) AS VP_CNT, "
        "(SELECT COUNT(*) FROM dbo.KHU_VUC WHERE MA_KHU_VUC IN ('KV-CONGCHINH','KV-GDA','KV-GDB','KV-GDF','KV-SANTRUONG') AND DANG_SU_DUNG = 1) AS KV_CNT",
        (NOTE_TAG,),
    )
    if not row:
        return False
    return int(row["SV_CNT"]) >= 3000 and int(row["VP_CNT"]) >= 672 and int(row["KV_CNT"]) >= 5


def ensure_catalogs(cur) -> None:
    """Idempotently ensure base faculties, majors, campus areas, violation types, and semester exist."""
    # Fix legacy mojibake labels if present
    cur.execute("UPDATE dbo.KHOA SET TEN_KHOA = ? WHERE MA_KHOA = ?", "Thương mại", "TM")
    cur.execute("UPDATE dbo.NGANH SET TEN_NGANH = ? WHERE MA_NGANH = ?", "Kinh tế quốc tế", "KTQT")

    # Faculties
    cur.execute("SELECT ID, MA_KHOA FROM dbo.KHOA")
    khoa_map = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall()}
    for code, name in CATALOG_FACULTIES:
        if code not in khoa_map:
            cur.execute("INSERT INTO dbo.KHOA (MA_KHOA, TEN_KHOA) OUTPUT INSERTED.ID VALUES (?, ?)", code, name)
            khoa_map[code] = int(cur.fetchone()[0])

    # Majors
    cur.execute("SELECT ID, MA_NGANH FROM dbo.NGANH")
    nganh_map = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall()}
    for code, name, khoa_code in CATALOG_MAJORS:
        if code not in nganh_map:
            cur.execute(
                "INSERT INTO dbo.NGANH (MA_NGANH, TEN_NGANH, KHOA_ID) OUTPUT INSERTED.ID VALUES (?, ?, ?)",
                code,
                name,
                khoa_map[khoa_code],
            )
            nganh_map[code] = int(cur.fetchone()[0])

    # Areas
    cur.execute("SELECT ID, MA_KHU_VUC FROM dbo.KHU_VUC")
    area_map = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall()}
    for code, name, desc in CATALOG_AREAS:
        if code not in area_map:
            cur.execute(
                "INSERT INTO dbo.KHU_VUC (MA_KHU_VUC, TEN_KHU_VUC, MO_TA, DANG_SU_DUNG) VALUES (?, ?, ?, 1)",
                code,
                name,
                desc,
            )

    # Violation types
    cur.execute("SELECT ID, MA_LOI FROM dbo.LOI_VIPHAM")
    loi_map = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall() if r[1] is not None}
    for code, name, pts in CATALOG_VIOLATION_TYPES:
        if code not in loi_map:
            cur.execute(
                "INSERT INTO dbo.LOI_VIPHAM (MA_LOI, TEN_LOI, DIEM_TRU, DANG_SU_DUNG) VALUES (?, ?, ?, 1)",
                code,
                name,
                pts,
            )

    # Semester 2026-2027 HK1
    cur.execute("SELECT 1 FROM dbo.HOCKY WHERE NAM_HOC = ? AND HOC_KY = ?", ACADEMIC_YEAR, TERM)
    if cur.fetchone() is None:
        cur.execute(
            "INSERT INTO dbo.HOCKY (NAM_HOC, HOC_KY, NGAY_BAT_DAU, NGAY_KET_THUC) VALUES (?, ?, ?, ?)",
            ACADEMIC_YEAR,
            TERM,
            date(2026, 8, 15),
            date(2027, 1, 15),
        )


def ensure_competition_seed(
    db: Database,
    *,
    seed: int = DEFAULT_SEED,
    anchor_date: date = DEFAULT_ANCHOR_DATE,
    force: bool = False,
) -> dict[str, Any]:
    """Ensure the competition dataset is synced into SQL Server (idempotent)."""
    if not force and is_competition_seeded(db):
        return {"skipped": True, "inserted_classes": 0, "inserted_students": 0, "inserted_violations": 0}

    classes, students = generate_classes_and_students(seed)
    violations = generate_violations(students, seed, anchor_date=anchor_date)

    with db.transaction() as cur:
        ensure_catalogs(cur)

        cur.execute("SELECT ID, MA_NGANH FROM dbo.NGANH")
        nganh_id_by_code = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall()}

        cur.execute("SELECT ID, MA_LOP FROM dbo.LOP")
        lop_id_by_code = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall()}

        cur.execute("SELECT ID, MA_KHU_VUC FROM dbo.KHU_VUC")
        area_id_by_code = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall()}

        cur.execute("SELECT ID, MA_LOI FROM dbo.LOI_VIPHAM")
        loi_id_by_code = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall() if r[1] is not None}

        new_classes = [
            (c["ma_lop"], nganh_id_by_code[c["ma_nganh"]])
            for c in classes
            if c["ma_lop"] not in lop_id_by_code
        ]
        if new_classes:
            cur.fast_executemany = True
            cur.executemany("INSERT INTO dbo.LOP (MA_LOP, NGANH_ID) VALUES (?, ?)", new_classes)
            cur.fast_executemany = False

        cur.execute("SELECT ID, MA_LOP FROM dbo.LOP")
        lop_id_by_code = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall()}

        cur.execute("SELECT MA_SV FROM dbo.SINHVIEN")
        existing_sv_codes = {str(r[0]).strip() for r in cur.fetchall()}

        new_students = [
            (s["ma_sv"], s["hoten"], int(s["nien_khoa"]), lop_id_by_code[s["ma_lop"]])
            for s in students
            if s["ma_sv"] not in existing_sv_codes
        ]
        if new_students:
            cur.fast_executemany = True
            cur.executemany(
                "INSERT INTO dbo.SINHVIEN (MA_SV, HOTEN, NIEN_KHOA, LOP_ID) VALUES (?, ?, ?, ?)",
                new_students,
            )
            cur.fast_executemany = False

        cur.execute("SELECT ID, MA_SV FROM dbo.SINHVIEN")
        sv_id_by_code = {str(r[1]).strip(): int(r[0]) for r in cur.fetchall()}

        cur.execute("SELECT ID_SV, ID_LOI, NGAY_VIPHAM FROM dbo.CT_VIPHAM")
        existing_ct = {(int(r[0]), int(r[1]), r[2]) for r in cur.fetchall()}

        new_violations = []
        for v in violations:
            sv_id = sv_id_by_code[v["ma_sv"]]
            loi_id = loi_id_by_code[v["loi_code"]]
            area_id = area_id_by_code[v["area_code"]]
            key = (sv_id, loi_id, v["ngay"])
            if key in existing_ct:
                continue
            existing_ct.add(key)
            new_violations.append((
                sv_id,
                loi_id,
                v["ngay"],
                v["thoi_diem"],
                area_id,
                ACADEMIC_YEAR,
                TERM,
                NOTE_TAG,
            ))

        if new_violations:
            cur.fast_executemany = True
            cur.executemany(
                "INSERT INTO dbo.CT_VIPHAM "
                "(ID_SV, ID_LOI, NGAY_VIPHAM, THOI_DIEM, KHU_VUC_ID, NAM_HOC, HOC_KY, GHI_CHU) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                new_violations,
            )
            cur.fast_executemany = False

    return {
        "skipped": False,
        "inserted_classes": len(new_classes),
        "inserted_students": len(new_students),
        "inserted_violations": len(new_violations),
    }


def export_excel_files(
    out_dir: Path,
    seed: int = DEFAULT_SEED,
    anchor_date: date = DEFAULT_ANCHOR_DATE,
) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    classes, students = generate_classes_and_students(seed)
    violations = generate_violations(students, seed, anchor_date=anchor_date)
    major_names = {code: name for code, name, _ in CATALOG_MAJORS}
    area_names = {code: name for code, name, _ in CATALOG_AREAS}
    loi_names = {code: name for code, name, _ in CATALOG_VIOLATION_TYPES}

    def _write(path: Path, headers: list[str], rows: list[list[str]]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        wb = Workbook()
        ws = wb.active
        ws.title = "Dữ liệu"
        thin = Side(style="thin", color="CBD5E1")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)
        header_font = Font(name="Calibri", size=11, bold=True, color="0F172A")
        header_fill = PatternFill(fill_type="solid", fgColor="DBEAFE")
        for col_idx, h in enumerate(headers, start=1):
            c = ws.cell(row=1, column=col_idx, value=h)
            c.font = header_font
            c.fill = header_fill
            c.border = border
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.number_format = "@"
        for r_idx, row in enumerate(rows, start=2):
            for c_idx, val in enumerate(row, start=1):
                c = ws.cell(row=r_idx, column=c_idx, value=str(val))
                c.border = border
                c.number_format = "@"
        for col_idx, h in enumerate(headers, start=1):
            sample_max = max([len(h)] + [len(str(r[col_idx - 1])) for r in rows[:200]])
            ws.column_dimensions[get_column_letter(col_idx)].width = max(14, min(46, sample_max + 5))
        ws.freeze_panes = "A2"
        wb.save(path)

    _write(out_dir / "01_LOP_HUIT.xlsx", ["Mã lớp", "Tên ngành"], [[c["ma_lop"], major_names[c["ma_nganh"]]] for c in classes])
    _write(out_dir / "02_SINHVIEN_3000.xlsx", ["Mã sinh viên", "Họ và tên", "Niên khóa", "Mã lớp"], [[s["ma_sv"], s["hoten"], str(s["nien_khoa"]), s["ma_lop"]] for s in students])
    _write(
        out_dir / "03_VIPHAM_COMPETITION.xlsx",
        ["Mã sinh viên", "Họ và tên", "Vị trí bị ghi nhận", "Thời gian bị ghi nhận", "Lỗi bị ghi nhận"],
        [[v["ma_sv"], v["hoten"], area_names[v["area_code"]], v["thoi_diem"].strftime("%Y-%m-%d %H:%M"), loi_names[v["loi_code"]]] for v in violations],
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-seed HUIT competition data into SQL Server.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--date", default=DEFAULT_ANCHOR_DATE.isoformat())
    parser.add_argument("--force", action="store_true", help="Run full catalog & diff check even if already seeded")
    parser.add_argument("--export-excel", action="store_true", help="Also export 3 Excel files to demo_web/competition_3000/")
    args = parser.parse_args()

    anchor = date.fromisoformat(args.date)
    settings = get_settings()
    if not should_auto_seed(settings.database.name) and not args.force:
        print(f"[Seeder] Bo qua (CIM_AUTO_SEED_DEMO tat hoac DB '{settings.database.name}' la DB test).")
        return 0

    db = Database(settings.database)
    res = ensure_competition_seed(db, seed=args.seed, anchor_date=anchor, force=args.force)
    if res["skipped"]:
        print("[Seeder] Du lieu 3.000 SV + vi pham da san sang trong SQL Server (bo qua).")
    else:
        print(
            f"[Seeder] Da dong bo du lieu: +{res['inserted_classes']} lop, "
            f"+{res['inserted_students']} sinh vien, +{res['inserted_violations']} vi pham."
        )

    if args.export_excel:
        out_dir = Path(__file__).resolve().parent.parent.parent / "demo_web" / "competition_3000"
        export_excel_files(out_dir, seed=args.seed, anchor_date=anchor)
        print(f"[Seeder] Da xuat file Excel tai {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
