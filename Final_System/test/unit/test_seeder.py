"""Unit tests for the deterministic HUIT auto-seeder (Final_System/api/seeder.py)."""
import re

from api.seeder import (
    generate_classes_and_students,
    generate_violations,
    should_auto_seed,
)


def test_seeder_generation_is_deterministic_and_valid_huit_format():
    cls1, sv1 = generate_classes_and_students(42)
    cls2, sv2 = generate_classes_and_students(42)
    assert cls1 == cls2
    assert sv1 == sv2
    assert len(cls1) == 92
    assert len(sv1) == 3000

    sv_codes = [s["ma_sv"] for s in sv1]
    assert len(set(sv_codes)) == 3000
    assert all(re.fullmatch(r"20\d{8}", c) for c in sv_codes)

    cls_codes = [c["ma_lop"] for c in cls1]
    assert len(set(cls_codes)) == 92
    assert all(re.fullmatch(r"1[3-6]DH[A-Z]+\d{2}", c) for c in cls_codes)

    vp1 = generate_violations(sv1, 42)
    vp2 = generate_violations(sv2, 42)
    assert vp1 == vp2
    assert len(vp1) == 672
    triples = [(v["ma_sv"], v["loi_code"], v["ngay"]) for v in vp1]
    assert len(set(triples)) == len(vp1)


def test_should_auto_seed_blocks_test_databases_and_respects_env():
    assert should_auto_seed("CampusIntegrityMonitor", "1") is True
    assert should_auto_seed("CampusIntegrityMonitor", None) is True
    assert should_auto_seed("CampusIntegrityMonitor_Test", "1") is False
    assert should_auto_seed("test_db", "1") is False
    assert should_auto_seed("", "1") is False
    assert should_auto_seed("CampusIntegrityMonitor", "0") is False
    assert should_auto_seed("CampusIntegrityMonitor", "false") is False
