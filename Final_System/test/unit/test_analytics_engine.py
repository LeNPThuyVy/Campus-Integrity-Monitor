"""Unit tests for the Data Science analytics engine, Bootstrap CI, and prompt builder integration."""
from pathlib import Path

import pytest

from ai.reporting.stats_prompt_builder import StatsPromptBuilder
from api.analytics_engine import (
    analyze_faculty_recidivism,
    build_spatiotemporal_heatmap,
    optimize_redflag_dispatch,
)
from evaluation.metrics import binary_report, bootstrap_ci


def test_heatmap_totals_and_anomaly_detection():
    areas = [
        {"id": 1, "name": "Cổng chính"},
        {"id": 2, "name": "Giảng đường A"},
        {"id": 3, "name": "Sân trường"},
    ]
    area_hour_rows = [
        {"area_id": 1, "area_name": "Cổng chính", "hour": 7, "count": 15},
        {"area_id": 1, "area_name": "Cổng chính", "hour": 9, "count": 3},
        {"area_id": 2, "area_name": "Giảng đường A", "hour": 9, "count": 2},
    ]
    wd_hour_rows = [
        {"weekday": 1, "hour": 7, "count": 15},
        {"weekday": 2, "hour": 9, "count": 5},
    ]

    hm = build_spatiotemporal_heatmap(area_hour_rows, wd_hour_rows, areas)
    assert hm["total"] == 20
    assert hm["max_cell"] == 15
    assert hm["anomaly_count"] >= 1
    assert hm["anomalies"][0]["area_name"] == "Cổng chính"
    assert hm["anomalies"][0]["hour"] == 7
    assert len(hm["area_x_hour"]) == 3
    assert len(hm["weekday_x_hour"]) == 7


def test_heatmap_empty_input():
    hm = build_spatiotemporal_heatmap([], [], [])
    assert hm["total"] == 0
    assert hm["anomaly_count"] == 0
    assert hm["area_x_hour"] == []
    assert len(hm["weekday_x_hour"]) == 7


def test_optimize_redflag_dispatch_beats_uniform_and_respects_constraints():
    areas = [
        {"id": 1, "name": "Cổng chính"},
        {"id": 2, "name": "Giảng đường A"},
        {"id": 3, "name": "Giảng đường B"},
        {"id": 4, "name": "Sân trường"},
    ]
    area_hour_rows = [
        {"area_id": 1, "area_name": "Cổng chính", "hour": 7, "count": 20},
        {"area_id": 2, "area_name": "Giảng đường A", "hour": 9, "count": 8},
        {"area_id": 3, "area_name": "Giảng đường B", "hour": 13, "count": 4},
        {"area_id": 4, "area_name": "Sân trường", "hour": 15, "count": 1},
    ]

    res = optimize_redflag_dispatch(area_hour_rows, areas, total_staff=4, shift="all", alpha=0.65, max_per_area=3)
    assert res["has_data"] is True
    assert res["allocated_staff"] <= 4
    assert all(0 <= it["recommended_staff"] <= 3 for it in res["items"])
    assert res["coverage_pct_opt"] >= res["coverage_pct_uniform"]
    assert res["coverage_lift_pp"] >= 0.0

    # Morning filter should only count hours 6..11 -> 20 + 8 = 28
    morning = optimize_redflag_dispatch(area_hour_rows, areas, total_staff=3, shift="morning", alpha=0.65, max_per_area=3)
    assert morning["total_violations"] == 28
    assert morning["allocated_staff"] == 3


def test_optimize_redflag_dispatch_empty_violations():
    areas = [{"id": 1, "name": "Cổng chính"}, {"id": 2, "name": "Sân trường"}]
    res = optimize_redflag_dispatch([], areas, total_staff=3)
    assert res["has_data"] is False
    assert res["total_violations"] == 0
    assert res["allocated_staff"] == 3


def test_faculty_recidivism_normalization_and_pareto():
    faculty_totals = [
        {"faculty_id": 1, "faculty_name": "CNTT", "student_total": 100},
        {"faculty_id": 2, "faculty_name": "Kinh tế", "student_total": 200},
        {"faculty_id": 3, "faculty_name": "Khoa trống", "student_total": 0},
    ]
    student_rows = [
        {"student_id": 10, "student_code": "SV01", "student_name": "An", "class_code": "14DHTH01", "faculty_id": 1, "faculty_name": "CNTT", "violation_count": 3},
        {"student_id": 11, "student_code": "SV02", "student_name": "Bình", "class_code": "14DHTH01", "faculty_id": 1, "faculty_name": "CNTT", "violation_count": 1},
        {"student_id": 12, "student_code": "SV03", "student_name": "Chi", "class_code": "14DHKT01", "faculty_id": 2, "faculty_name": "Kinh tế", "violation_count": 2},
    ]
    rc = analyze_faculty_recidivism(student_rows, faculty_totals)
    assert rc["total_records"] == 6
    assert rc["unique_students"] == 3
    assert rc["repeat_students"] == 2
    assert rc["repeat_violation_share_pct"] == pytest.approx(5 / 6 * 100, abs=0.2)
    assert rc["top_faculty"]["faculty_name"] == "CNTT"
    assert rc["top_faculty"]["rate_per_100"] == pytest.approx(4.0)
    empty_fac = next(f for f in rc["by_faculty"] if f["faculty_name"] == "Khoa trống")
    assert empty_fac["rate_per_100"] == 0.0


def test_bootstrap_ci_reproducible_and_bounded():
    y_true = [True, True, True, False, False, False, True, False, True, True]
    y_pred = [True, True, False, False, False, True, True, False, True, True]
    est = binary_report(y_true, y_pred)["f1"]
    lo1, hi1 = bootstrap_ci(y_true, y_pred, lambda yt, yp: binary_report(yt, yp)["f1"], n_boot=300, seed=42)
    lo2, hi2 = bootstrap_ci(y_true, y_pred, lambda yt, yp: binary_report(yt, yp)["f1"], n_boot=300, seed=42)
    assert lo1 == pytest.approx(lo2) and hi1 == pytest.approx(hi2)
    assert 0.0 <= lo1 <= est <= hi1 <= 1.0


def test_stats_prompt_builder_includes_decision_support():
    prompt_path = Path(__file__).resolve().parents[2] / "ai" / "reporting" / "prompt" / "report_stats_prompt.yaml"
    builder = StatsPromptBuilder(prompt_path)
    summary = {
        "total": 12,
        "by_type": [{"name": "Sai đồng phục", "count": 12}],
        "peak_hour": {"label": "07:00-07:59", "count": 8},
        "peak_area": {"name": "Cổng chính", "count": 9},
        "decision_support": {
            "anomalies": [{"area_name": "Cổng chính", "hour_label": "07:00–07:59", "count": 8, "z_score": 2.4}],
            "dispatch": {"recommendation_text": "Bố trí 3 người tại Cổng chính."},
            "top_faculties": [{"faculty_name": "CNTT", "violation_count": 7, "rate_per_100": 14.0}],
            "repeat_violation_share_pct": 41.7,
        },
    }
    prompt = builder.build_from_sql_summary("Tháng 12/2026", [], summary, [])
    assert "ĐỀ XUẤT ĐIỀU PHỐI" in prompt
    assert "Bố trí 3 người tại Cổng chính." in prompt
    assert "41.7%" in prompt

    fb = builder.build_fallback_analysis("Tháng 12/2026", summary)
    assert "Bố trí 3 người tại Cổng chính." in fb
