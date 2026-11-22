"""
Stage 1b: Curate and crop-harmonize legacy Dataset_train_uniform_final.

Fixes the 4 root causes found in Stage 0 diagnostics:
1. Removes non-image files (metadata.csv), stock photos (pexels-*), web portraits (non_*, Non_*),
   and ultra-blurry tiny thumbnails (< min_side px).
2. Harmonizes framing to match the target crop preset (shirt_focused: collar+chest+sleeves,
   no face, no legs) so legacy campus crops match live camera crops.
3. Deduplicates near-identical sequential frames via perceptual dHash.
4. Caps per source_group & downscales oversized HD images (max_side=448) so resolution
   is never a class shortcut.

Outputs:
    train_final_version/data/curated_legacy/{Uniform,Non_Uniform}/*.jpg
    train_final_version/data/legacy_manifest.csv

Usage:
    py -3.12 train_final_version/01b_curate_legacy.py --smoke
    py -3.12 train_final_version/01b_curate_legacy.py
"""
from __future__ import annotations

import argparse
import csv
import random
import re
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from crop_utils import (
    CLASS_NAMES,
    IMAGE_EXTS,
    REPO_ROOT,
    TRAIN_FINAL_DIR,
    compute_dhash,
    dhash_hex,
    hamming_dist,
    image_stats_bgr,
    imread_unicode,
    imwrite_unicode,
    safe_rmtree,
)

MANIFEST_FIELDS = [
    "crop_path",
    "label",
    "source_group",
    "clip_group",
    "orig_path",
    "width",
    "height",
    "wh_ratio",
    "luma_mean",
    "dhash",
    "crop_preset",
]


def classify_legacy_source(bn: str) -> str:
    if bn.startswith("dp_goc"):
        return "legacy_dp_goc"
    if bn.startswith("dp_"):
        return "legacy_dp_other"
    if bn.startswith("campus_images"):
        return "legacy_campus"
    if bn.startswith("bosung_"):
        return "legacy_bosung"
    if re.match(r"^\d{8}_", bn):
        return "legacy_20260112"
    if bn.lower().startswith("non"):
        return "legacy_web_non"
    if bn.startswith("pexels"):
        return "legacy_pexels"
    return "legacy_other"


def clip_group_for_legacy(bn: str, src_group: str) -> str:
    stem = Path(bn).stem
    if src_group == "legacy_20260112":
        m = re.match(r"^(\d{8}_\d{6})", stem)
        return f"{src_group}__{m.group(1)}" if m else src_group
    if src_group == "legacy_campus":
        m = re.match(r"^(campus_images_\d+)", stem)
        if m:
            # Bucket sequential campus image IDs by hundreds to keep neighboring frames in one group
            idx = int(m.group(1).split("_")[-1])
            return f"legacy_campus_b{idx // 50:03d}"
    if src_group == "legacy_bosung":
        m = re.match(r"^(bosung_[A-Za-z0-9]+)", stem)
        return m.group(1) if m else src_group
    if src_group == "legacy_dp_goc":
        m = re.match(r"^dp_goc_(\d+)", stem)
        if m:
            idx = int(m.group(1))
            return f"legacy_dp_b{idx // 100:03d}"
    return f"{src_group}__{stem}"


def harmonize_legacy_crop(bgr: np.ndarray, src_group: str, preset_name: str) -> np.ndarray:
    """Trim head/pants on legacy crops so all training images share shirt-focused geometry."""
    h, w = bgr.shape[:2]
    aspect = h / max(1, w)
    if preset_name == "prod_legacy":
        return bgr

    # shirt_focused harmonization:
    if src_group in ("legacy_20260112", "legacy_bosung"):
        # Confirmed from metadata.csv: cropped [0..0.60] -> head is in top ~25%, shirt is 0.25..1.0
        y1 = int(h * 0.24)
        return bgr[y1:h, :]
    if src_group == "legacy_campus":
        if aspect >= 1.70:
            # Full-body standing crop: remove head (top 14%) and legs (below 60%)
            y1, y2 = int(h * 0.14), int(h * 0.62)
            return bgr[y1 : max(y1 + 1, y2), :]
        if aspect >= 1.20:
            # Upper-body crop including head
            y1, y2 = int(h * 0.20), int(h * 0.94)
            return bgr[y1 : max(y1 + 1, y2), :]
        return bgr
    if src_group in ("legacy_dp_goc", "legacy_dp_other"):
        # Mostly already shirt-only; if rare tall head+torso appears (h/w >= 1.85), trim top 14%
        if aspect >= 1.85:
            y1, y2 = int(h * 0.14), int(h * 0.78)
            return bgr[y1 : max(y1 + 1, y2), :]
        return bgr
    return bgr


def downscale_cap(bgr: np.ndarray, max_side: int = 448) -> np.ndarray:
    h, w = bgr.shape[:2]
    longest = max(h, w)
    if longest <= max_side:
        return bgr
    scale = max_side / longest
    return cv2.resize(
        bgr,
        (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
        interpolation=cv2.INTER_AREA,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Curate and crop-harmonize Dataset_train_uniform_final.")
    parser.add_argument(
        "--legacy-dir",
        type=Path,
        default=REPO_ROOT / "Training" / "workspace_training_09252026" / "Dataset_train_uniform_final",
    )
    parser.add_argument("--out-dir", type=Path, default=TRAIN_FINAL_DIR / "data" / "curated_legacy")
    parser.add_argument("--crop-preset", default="shirt_focused", choices=("shirt_focused", "prod_legacy"))
    parser.add_argument("--min-side", type=int, default=56, help="Drop crops narrower/shorter than this.")
    parser.add_argument("--max-side", type=int, default=448, help="Cap max resolution to remove HD-vs-SD bias.")
    parser.add_argument("--dedup-dist", type=int, default=5, help="Perceptual dHash Hamming threshold.")
    parser.add_argument("--include-web-non", action="store_true", help="Keep web portrait non/Non images.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--smoke", action="store_true", help="Run fast smoke test on max 30 files per class.")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    if not args.legacy_dir.exists():
        raise SystemExit(f"Legacy directory not found: {args.legacy_dir}")

    # Per (label, source_group) caps so legacy campus data complements new data without dominating
    caps = {
        ("Uniform", "legacy_dp_goc"): 850,
        ("Uniform", "legacy_dp_other"): 150,
        ("Uniform", "legacy_20260112"): 180,
        ("Uniform", "legacy_bosung"): 180,
        ("Uniform", "legacy_campus"): 200,
        ("Non_Uniform", "legacy_campus"): 1200,
        ("Non_Uniform", "legacy_bosung"): 180,
        ("Non_Uniform", "legacy_web_non"): 150,
    }
    if args.smoke:
        caps = {k: 10 for k in caps}

    candidates: dict[tuple[str, str], list[Path]] = defaultdict(list)
    skipped_counts: dict[str, int] = defaultdict(int)

    for split in ("train", "val", "test"):
        for cls in CLASS_NAMES:
            folder = args.legacy_dir / split / cls
            if not folder.exists():
                continue
            for p in sorted(folder.iterdir()):
                if not (p.is_file() and p.suffix.lower() in IMAGE_EXTS):
                    skipped_counts["non_image"] += 1
                    continue
                src = classify_legacy_source(p.name)
                if src == "legacy_pexels":
                    skipped_counts["pexels"] += 1
                    continue
                if src == "legacy_web_non" and not args.include_web_non:
                    skipped_counts["web_non"] += 1
                    continue
                candidates[(cls, src)].append(p)

    # Clear previous curated output to stay idempotent
    safe_rmtree(args.out_dir)

    rows: list[dict] = []
    for (cls, src), paths in sorted(candidates.items()):
        rng.shuffle(paths)
        cap = caps.get((cls, src), 200 if not args.smoke else 10)
        seen_hashes: list[int] = []
        kept = 0

        for p in paths:
            if kept >= cap:
                break
            bgr = imread_unicode(p)
            if bgr is None:
                skipped_counts["unreadable"] += 1
                continue
            if min(bgr.shape[:2]) < args.min_side:
                skipped_counts["too_small"] += 1
                continue

            cropped = harmonize_legacy_crop(bgr, src, args.crop_preset)
            if cropped.size == 0 or min(cropped.shape[:2]) < max(40, args.min_side - 12):
                skipped_counts["too_small_after_crop"] += 1
                continue

            cropped = downscale_cap(cropped, args.max_side)
            dh = compute_dhash(cropped)
            if any(hamming_dist(dh, old_h) <= args.dedup_dist for old_h in seen_hashes):
                skipped_counts["near_duplicate"] += 1
                continue

            seen_hashes.append(dh)
            kept += 1
            out_path = args.out_dir / cls / f"{src}__{p.stem}.jpg"
            if not imwrite_unicode(out_path, cropped, quality=92):
                continue

            stats = image_stats_bgr(cropped)
            rows.append({
                "crop_path": str(out_path.relative_to(TRAIN_FINAL_DIR)).replace("\\", "/"),
                "label": cls,
                "source_group": src,
                "clip_group": clip_group_for_legacy(p.name, src),
                "orig_path": str(p.relative_to(REPO_ROOT)).replace("\\", "/"),
                **stats,
                "dhash": dhash_hex(dh),
                "crop_preset": args.crop_preset,
            })
        print(f"  {cls:11s} | {src:16s} -> kept {kept:4d} / {len(paths)}")

    manifest_path = args.out_dir.parent / "legacy_manifest.csv"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"\nSkipped breakdown: {dict(skipped_counts)}")
    print(f"Total curated legacy crops: {len(rows)} | Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
