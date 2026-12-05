"""Data Science Analytics & Prescriptive Dispatch Engine.

Provides:
1. Spatio-temporal 2D heatmaps (Area x Hour, Weekday x Hour) with Z-score anomaly detection.
2. Submodular Marginal-Gain Greedy optimization for Red-Flag team deployment vs uniform baseline.
3. Faculty & class normalized risk scoring (per 100 students) + recidivism / Pareto concentration.
"""
from __future__ import annotations

import math
from typing import Any

ACTIVE_HOURS: list[int] = list(range(6, 19))  # 06:00 - 18:59

SHIFTS: dict[str, tuple[int, int, str]] = {
    "all": (0, 23, "Cả ngày"),
    "morning": (6, 11, "Ca sáng (06:00–11:59)"),
    "afternoon": (12, 17, "Ca chiều (12:00–17:59)"),
    "evening": (18, 22, "Ca tối (18:00–22:59)"),
}

WEEKDAY_NAMES: list[str] = [
    "Thứ 2",
    "Thứ 3",
    "Thứ 4",
    "Thứ 5",
    "Thứ 6",
    "Thứ 7",
    "Chủ nhật",
]


def _round(value: float, digits: int = 2) -> float:
    return round(float(value), digits)


def build_spatiotemporal_heatmap(
    area_hour_rows: list[dict[str, Any]],
    weekday_hour_rows: list[dict[str, Any]],
    areas: list[dict[str, Any]],
    active_hours: list[int] = ACTIVE_HOURS,
    z_threshold: float = 1.5,
) -> dict[str, Any]:
    """Build Area x Hour and Weekday x Hour 2D matrices with Z-score anomaly flags."""
    area_map: dict[int, str] = {int(a["id"]): str(a["name"]) for a in areas if a.get("id") is not None}
    for row in area_hour_rows:
        aid = int(row.get("area_id") or 0)
        if aid not in area_map:
            area_map[aid] = str(row.get("area_name") or (f"Khu vực #{aid}" if aid else "Khu vực chung"))

    area_counts: dict[tuple[int, int], int] = {}
    total = 0
    for row in area_hour_rows:
        aid = int(row.get("area_id") or 0)
        hour = int(row.get("hour") or 0)
        cnt = max(0, int(row.get("count") or 0))
        area_counts[(aid, hour)] = area_counts.get((aid, hour), 0) + cnt
        total += cnt

    # Compute mean & std across all active area x hour cells for anomaly detection
    all_cell_values: list[int] = []
    sorted_area_ids = sorted(
        area_map.keys(),
        key=lambda aid: (-sum(area_counts.get((aid, h), 0) for h in active_hours), aid),
    )
    for aid in sorted_area_ids:
        for h in active_hours:
            all_cell_values.append(area_counts.get((aid, h), 0))

    n_cells = len(all_cell_values)
    mean_val = (sum(all_cell_values) / n_cells) if n_cells else 0.0
    variance = (sum((v - mean_val) ** 2 for v in all_cell_values) / n_cells) if n_cells else 0.0
    std_val = math.sqrt(variance)

    area_rows: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    max_cell = 0

    for aid in sorted_area_ids:
        row_total = sum(area_counts.get((aid, h), 0) for h in active_hours)
        # Include out-of-window hours in row total if any existed
        extra_total = sum(
            cnt for (k_aid, k_h), cnt in area_counts.items() if k_aid == aid and k_h not in active_hours
        )
        full_row_total = row_total + extra_total
        cells: list[dict[str, Any]] = []
        for h in active_hours:
            cnt = area_counts.get((aid, h), 0)
            if cnt > max_cell:
                max_cell = cnt
            z_score = ((cnt - mean_val) / std_val) if std_val > 1e-9 else 0.0
            is_anom = bool(cnt >= 2 and z_score >= z_threshold)
            pct = (cnt / total * 100.0) if total > 0 else 0.0
            cell = {
                "hour": h,
                "label": f"{h:02d}:00–{h:02d}:59",
                "count": cnt,
                "pct_of_total": _round(pct, 1),
                "z_score": _round(z_score, 2),
                "is_anomaly": is_anom,
            }
            cells.append(cell)
            if is_anom:
                anomalies.append({
                    "area_id": aid,
                    "area_name": area_map[aid],
                    "hour": h,
                    "hour_label": f"{h:02d}:00–{h:02d}:59",
                    "count": cnt,
                    "pct_of_total": _round(pct, 1),
                    "z_score": _round(z_score, 2),
                })
        area_rows.append({
            "area_id": aid,
            "area_name": area_map[aid],
            "total": full_row_total,
            "cells": cells,
        })

    anomalies.sort(key=lambda item: (-item["count"], -item["z_score"], item["area_id"]))

    # Weekday x Hour matrix (1 = Mon .. 7 = Sun)
    wd_counts: dict[tuple[int, int], int] = {}
    for row in weekday_hour_rows:
        wd = int(row.get("weekday") or 1)
        hour = int(row.get("hour") or 0)
        cnt = max(0, int(row.get("count") or 0))
        if 1 <= wd <= 7:
            wd_counts[(wd, hour)] = wd_counts.get((wd, hour), 0) + cnt

    wd_values = [wd_counts.get((wd, h), 0) for wd in range(1, 8) for h in active_hours]
    wd_mean = (sum(wd_values) / len(wd_values)) if wd_values else 0.0
    wd_std = math.sqrt(sum((v - wd_mean) ** 2 for v in wd_values) / len(wd_values)) if wd_values else 0.0

    weekday_rows: list[dict[str, Any]] = []
    max_wd_cell = 0
    for wd in range(1, 8):
        cells = []
        row_total = sum(cnt for (k_wd, _), cnt in wd_counts.items() if k_wd == wd)
        for h in active_hours:
            cnt = wd_counts.get((wd, h), 0)
            if cnt > max_wd_cell:
                max_wd_cell = cnt
            z_score = ((cnt - wd_mean) / wd_std) if wd_std > 1e-9 else 0.0
            cells.append({
                "hour": h,
                "label": f"{h:02d}:00–{h:02d}:59",
                "count": cnt,
                "pct_of_total": _round((cnt / total * 100.0) if total > 0 else 0.0, 1),
                "z_score": _round(z_score, 2),
                "is_anomaly": bool(cnt >= 2 and z_score >= z_threshold),
            })
        weekday_rows.append({
            "weekday": wd,
            "weekday_name": WEEKDAY_NAMES[wd - 1],
            "total": row_total,
            "cells": cells,
        })

    return {
        "hours": active_hours,
        "hour_labels": [f"{h:02d}h" for h in active_hours],
        "total": total,
        "max_cell": max_cell,
        "max_weekday_cell": max_wd_cell,
        "mean_cell": _round(mean_val, 2),
        "std_cell": _round(std_val, 2),
        "z_threshold": z_threshold,
        "anomaly_count": len(anomalies),
        "anomalies": anomalies[:8],
        "area_x_hour": area_rows,
        "weekday_x_hour": weekday_rows,
    }


def optimize_redflag_dispatch(
    area_hour_rows: list[dict[str, Any]],
    areas: list[dict[str, Any]],
    total_staff: int = 5,
    shift: str = "all",
    alpha: float = 0.65,
    max_per_area: int = 3,
) -> dict[str, Any]:
    """Allocate K Red-Flag team members across areas via exact submodular Marginal-Gain Greedy.

    Objective: maximize sum_a lambda_a * (1 - (1 - alpha) ** n_a)
    subject to sum_a n_a <= K, 0 <= n_a <= max_per_area.
    """
    if shift not in SHIFTS:
        shift = "all"
    start_h, end_h, shift_label = SHIFTS[shift]
    total_staff = max(1, min(30, int(total_staff)))
    alpha = max(0.1, min(0.95, float(alpha)))
    max_per_area = max(1, min(10, int(max_per_area)))

    area_map: dict[int, str] = {int(a["id"]): str(a["name"]) for a in areas if a.get("id") is not None}
    for row in area_hour_rows:
        aid = int(row.get("area_id") or 0)
        if aid not in area_map:
            area_map[aid] = str(row.get("area_name") or (f"Khu vực #{aid}" if aid else "Khu vực chung"))

    area_counts: dict[int, int] = {aid: 0 for aid in area_map}
    area_hours: dict[int, dict[int, int]] = {aid: {} for aid in area_map}

    for row in area_hour_rows:
        aid = int(row.get("area_id") or 0)
        hour = int(row.get("hour") or 0)
        cnt = max(0, int(row.get("count") or 0))
        if start_h <= hour <= end_h:
            area_counts[aid] = area_counts.get(aid, 0) + cnt
            area_hours.setdefault(aid, {})[hour] = area_hours.get(aid, {}).get(hour, 0) + cnt

    area_ids = list(area_map.keys())
    total_in_shift = sum(area_counts.values())

    if not area_ids:
        return {
            "has_data": False,
            "shift": shift,
            "shift_label": shift_label,
            "total_staff": total_staff,
            "allocated_staff": 0,
            "alpha": alpha,
            "max_per_area": max_per_area,
            "total_violations": 0,
            "expected_covered_opt": 0.0,
            "expected_covered_uniform": 0.0,
            "coverage_pct_opt": 0.0,
            "coverage_pct_uniform": 0.0,
            "coverage_lift_pp": 0.0,
            "relative_gain_pct": 0.0,
            "items": [],
            "recommendation_text": "Chưa có dữ liệu khu vực để lập phương án điều phối.",
        }

    # Baseline: uniform round-robin allocation across all areas sorted by area_id
    alloc_uni: dict[int, int] = {aid: 0 for aid in area_ids}
    ordered_for_uni = sorted(area_ids)
    remaining_uni = min(total_staff, len(area_ids) * max_per_area)
    idx = 0
    while remaining_uni > 0:
        aid = ordered_for_uni[idx % len(ordered_for_uni)]
        if alloc_uni[aid] < max_per_area:
            alloc_uni[aid] += 1
            remaining_uni -= 1
        idx += 1

    alloc_opt: dict[int, int] = {aid: 0 for aid in area_ids}
    if total_in_shift > 0:
        for _ in range(total_staff):
            best_aid = None
            best_gain = 0.0
            for aid in area_ids:
                n_a = alloc_opt[aid]
                if n_a >= max_per_area:
                    continue
                lam = float(area_counts[aid])
                gain = lam * alpha * ((1.0 - alpha) ** n_a)
                if gain > best_gain + 1e-12:
                    best_gain = gain
                    best_aid = aid
                elif best_aid is not None and abs(gain - best_gain) <= 1e-12 and gain > 0:
                    if area_counts[aid] > area_counts[best_aid] or (
                        area_counts[aid] == area_counts[best_aid] and aid < best_aid
                    ):
                        best_aid = aid
            if best_aid is None or best_gain <= 0:
                break
            alloc_opt[best_aid] += 1
        has_data = True
    else:
        alloc_opt = dict(alloc_uni)
        has_data = False

    def _area_cov_prob(n: int) -> float:
        return 1.0 - ((1.0 - alpha) ** n) if n > 0 else 0.0

    expected_opt = sum(area_counts[aid] * _area_cov_prob(alloc_opt[aid]) for aid in area_ids)
    n_areas = len(area_ids)
    k_eff = min(total_staff, n_areas * max_per_area)
    q, r = divmod(k_eff, n_areas)
    p_uni = ((n_areas - r) / n_areas) * _area_cov_prob(q) + (r / n_areas) * _area_cov_prob(q + 1)
    expected_uni = total_in_shift * p_uni

    cov_pct_opt = (expected_opt / total_in_shift * 100.0) if total_in_shift > 0 else 0.0
    cov_pct_uni = (expected_uni / total_in_shift * 100.0) if total_in_shift > 0 else 0.0
    lift_pp = cov_pct_opt - cov_pct_uni
    rel_gain = ((expected_opt - expected_uni) / expected_uni * 100.0) if expected_uni > 1e-9 else 0.0

    items: list[dict[str, Any]] = []
    for aid in sorted(area_ids, key=lambda x: (-alloc_opt[x], -area_counts[x], x)):
        cnt = area_counts[aid]
        share_pct = (cnt / total_in_shift * 100.0) if total_in_shift > 0 else 0.0
        rec_staff = alloc_opt[aid]
        uni_staff = alloc_uni[aid]

        hours_sorted = sorted(area_hours.get(aid, {}).items(), key=lambda kv: (-kv[1], kv[0]))
        peak_hours = [f"{h:02d}:00–{h:02d}:59 ({c})" for h, c in hours_sorted[:2] if c > 0]

        if not has_data:
            priority = "BINH_THUONG"
        elif share_pct >= 25.0 or rec_staff >= 2:
            priority = "CAO"
        elif share_pct >= 10.0 or rec_staff == 1:
            priority = "TRUNG_BINH"
        else:
            priority = "THAP"

        items.append({
            "area_id": aid,
            "area_name": area_map[aid],
            "violation_count": cnt,
            "share_pct": _round(share_pct, 1),
            "peak_hours": peak_hours,
            "recommended_staff": rec_staff,
            "uniform_staff": uni_staff,
            "expected_covered": _round(cnt * _area_cov_prob(rec_staff), 2),
            "area_coverage_pct": _round(_area_cov_prob(rec_staff) * 100.0, 1),
            "priority": priority,
        })

    if has_data:
        active_posts = [f"{it['area_name']} ({it['recommended_staff']} người)" for it in items if it["recommended_staff"] > 0]
        posts_str = ", ".join(active_posts) if active_posts else "chưa phân bổ"
        rec_text = (
            f"Với {total_staff} thành viên Đội Cờ Đỏ trong {shift_label.lower()}, mô hình đề xuất bố trí tại: "
            f"{posts_str}. Độ phủ vi phạm kỳ vọng đạt {cov_pct_opt:.1f}% ({expected_opt:.1f}/{total_in_shift} lượt), "
            f"cao hơn +{lift_pp:.1f} điểm % (+{rel_gain:.1f}% hiệu quả tương đối) so với phân bổ đều ({cov_pct_uni:.1f}%)."
        )
    else:
        rec_text = (
            f"Chưa có dữ liệu vi phạm trong {shift_label.lower()} thuộc kỳ lọc — "
            f"hệ thống áp dụng phương án trực tuần tra đều mặc định ({total_staff} thành viên)."
        )

    return {
        "has_data": has_data,
        "shift": shift,
        "shift_label": shift_label,
        "total_staff": total_staff,
        "allocated_staff": sum(alloc_opt.values()),
        "alpha": alpha,
        "max_per_area": max_per_area,
        "total_violations": total_in_shift,
        "expected_covered_opt": _round(expected_opt, 2),
        "expected_covered_uniform": _round(expected_uni, 2),
        "coverage_pct_opt": _round(cov_pct_opt, 1),
        "coverage_pct_uniform": _round(cov_pct_uni, 1),
        "coverage_lift_pp": _round(lift_pp, 1),
        "relative_gain_pct": _round(rel_gain, 1),
        "items": items,
        "recommendation_text": rec_text,
    }


def analyze_faculty_recidivism(
    student_violation_rows: list[dict[str, Any]],
    faculty_totals: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute normalized risk per 100 students by faculty/class and Pareto recidivism metrics."""
    fac_info: dict[int, dict[str, Any]] = {}
    for f in faculty_totals:
        fid = int(f.get("faculty_id") or 0)
        fac_info[fid] = {
            "faculty_id": fid,
            "faculty_name": str(f.get("faculty_name") or "Chưa phân khoa"),
            "student_total": max(0, int(f.get("student_total") or 0)),
            "violation_count": 0,
            "unique_offenders": 0,
            "repeat_offenders": 0,
        }

    total_records = 0
    unique_students = 0
    repeat_students = 0
    repeat_violation_records = 0
    repeat_offenders_list: list[dict[str, Any]] = []
    class_agg: dict[tuple[str, str], dict[str, Any]] = {}

    for row in student_violation_rows:
        cnt = max(0, int(row.get("violation_count") or 0))
        if cnt <= 0:
            continue
        fid = int(row.get("faculty_id") or 0)
        fname = str(row.get("faculty_name") or "Chưa phân khoa")
        if fid not in fac_info:
            fac_info[fid] = {
                "faculty_id": fid,
                "faculty_name": fname,
                "student_total": 0,
                "violation_count": 0,
                "unique_offenders": 0,
                "repeat_offenders": 0,
            }

        fac = fac_info[fid]
        fac["violation_count"] += cnt
        fac["unique_offenders"] += 1
        total_records += cnt
        unique_students += 1

        cls_code = str(row.get("class_code") or "—")
        cls_entry = class_agg.setdefault(
            (cls_code, fname),
            {"class_code": cls_code, "faculty_name": fname, "violation_count": 0, "unique_offenders": 0, "repeat_offenders": 0},
        )
        cls_entry["violation_count"] += cnt
        cls_entry["unique_offenders"] += 1

        if cnt >= 2:
            fac["repeat_offenders"] += 1
            cls_entry["repeat_offenders"] += 1
            repeat_students += 1
            repeat_violation_records += cnt
            repeat_offenders_list.append({
                "student_id": row.get("student_id"),
                "student_code": str(row.get("student_code") or ""),
                "student_name": str(row.get("student_name") or ""),
                "class_code": cls_code,
                "faculty_name": fname,
                "violation_count": cnt,
            })

    by_faculty: list[dict[str, Any]] = []
    for fac in fac_info.values():
        st = fac["student_total"]
        vc = fac["violation_count"]
        uo = fac["unique_offenders"]
        ro = fac["repeat_offenders"]
        rate_100 = (vc / st * 100.0) if st > 0 else 0.0
        recid_pct = (ro / uo * 100.0) if uo > 0 else 0.0
        if rate_100 >= 15.0 or (vc >= 5 and recid_pct >= 25.0):
            risk = "CAO"
        elif rate_100 >= 5.0 or vc >= 2:
            risk = "TRUNG_BINH"
        else:
            risk = "THAP"
        by_faculty.append({
            **fac,
            "rate_per_100": _round(rate_100, 2),
            "recidivism_rate_pct": _round(recid_pct, 1),
            "risk_level": risk,
        })

    by_faculty.sort(key=lambda item: (-item["rate_per_100"], -item["violation_count"], item["faculty_name"]))
    repeat_offenders_list.sort(key=lambda item: (-item["violation_count"], item["student_code"]))
    top_classes = sorted(
        class_agg.values(),
        key=lambda item: (-item["violation_count"], -item["repeat_offenders"], item["class_code"]),
    )[:10]

    recid_rate_overall = (repeat_students / unique_students * 100.0) if unique_students > 0 else 0.0
    repeat_share_pct = (repeat_violation_records / total_records * 100.0) if total_records > 0 else 0.0

    return {
        "total_records": total_records,
        "unique_students": unique_students,
        "repeat_students": repeat_students,
        "repeat_violation_records": repeat_violation_records,
        "recidivism_rate_pct": _round(recid_rate_overall, 1),
        "repeat_violation_share_pct": _round(repeat_share_pct, 1),
        "top_faculty": by_faculty[0] if (by_faculty and by_faculty[0]["violation_count"] > 0) else None,
        "by_faculty": by_faculty,
        "top_classes": top_classes,
        "repeat_offenders": repeat_offenders_list[:10],
    }
