"""CLI wrapper delegating to Final_System/api/seeder.py (single source of truth).

Usage (always run with py -3.12):
    py -3.12 data_science/seed_competition_data.py --seed 42 --seed-db --export-excel
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FINAL_SYSTEM_DIR = REPO_ROOT / "Final_System"
OUT_EXCEL_DIR = REPO_ROOT / "demo_web" / "competition_3000"

if str(FINAL_SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(FINAL_SYSTEM_DIR))

from api.database import Database  # noqa: E402
from api.seeder import (  # noqa: E402
    DEFAULT_ANCHOR_DATE,
    DEFAULT_SEED,
    ensure_competition_seed,
    export_excel_files,
    generate_classes_and_students,
    generate_violations,
)
from api.settings import get_settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed 3,000 HUIT students and demo violations.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--seed-db", action="store_true")
    parser.add_argument("--export-excel", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--date", default=DEFAULT_ANCHOR_DATE.isoformat(), help="Anchor date YYYY-MM-DD")
    args = parser.parse_args()

    anchor = date.fromisoformat(args.date)
    classes, students = generate_classes_and_students(args.seed)
    violations = generate_violations(students, args.seed, anchor_date=anchor)
    print(f"[GEN] Classes: {len(classes)} | Students: {len(students)} | Violations: {len(violations)}")

    if args.seed_db:
        db = Database(get_settings().database)
        res = ensure_competition_seed(db, seed=args.seed, anchor_date=anchor, force=args.force)
        print(
            f"[DB] skipped={res['skipped']}, inserted_classes={res['inserted_classes']}, "
            f"inserted_students={res['inserted_students']}, inserted_violations={res['inserted_violations']}"
        )

    if args.export_excel:
        export_excel_files(OUT_EXCEL_DIR, seed=args.seed, anchor_date=anchor)
        print(f"[EXCEL] Exported to {OUT_EXCEL_DIR}")


if __name__ == "__main__":
    main()
