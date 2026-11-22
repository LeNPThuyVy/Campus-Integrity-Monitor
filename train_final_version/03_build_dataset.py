"""
Stage 3: Merge reviewed new crops + curated legacy crops into a leak-free, clip-grouped
dataset (train / val / optional home_test) and package dataset_<version>.zip for Colab.

Never reads Final_System/evaluation/videos/ (kept strictly held-out).

Usage:
    py -3.12 train_final_version/03_build_dataset.py --version v1 --smoke
    py -3.12 train_final_version/03_build_dataset.py --version v1
"""
from __future__ import annotations

import argparse
import csv
import math
import random
import re
import shutil
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from crop_utils import (
    CLASS_NAMES,
    IMAGE_EXTS,
    TRAIN_FINAL_DIR,
    compute_dhash,
    dhash_hex,
    hamming_dist,
    image_stats_bgr,
    imread_unicode,
    infer_occlusion_tag,
    is_occluded_tag,
    safe_rmtree,
)

SPLIT_FIELDS = [
    "rel_path",
    "split",
    "label",
    "target",
    "source_group",
    "clip_group",
    "occlusion_tag",
    "is_hard",
    "weight",
    "width",
    "height",
    "luma_mean",
    "dhash",
]


def load_csv_map(path: Path, key_col: str) -> dict[str, dict]:
    if not path.exists():
        return {}
    out = {}
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            out[row[key_col]] = row
    return out


def infer_clip_group(fname: str, src_group: str) -> str:
    stem = Path(fname).stem
    # Format from 01_extract_crops: <source_group>__<video_stem>__t<id>_f<frame>
    m = re.match(r"^(.+?)__t\d+_f\d+$", stem)
    if m:
        return m.group(1)
    return f"{src_group}__{stem}"


def collect_new_items(train_dir: Path, extracted_meta: dict[str, dict]) -> list[dict]:
    review_dir = train_dir / "review_queue"
    extracted_dir = train_dir / "data" / "extracted_new"
    items: list[dict] = []

    if review_dir.exists():
        roots = [
            review_dir / "01_CHECK_CONFLICTS_AND_UNCERTAIN",
            review_dir / "02_HIGH_CONFIDENCE_OK",
        ]
    elif extracted_dir.exists():
        roots = [extracted_dir]
    else:
        return []

    seen_names: set[str] = set()
    for root in roots:
        for cls in CLASS_NAMES:
            cls_dir = root / cls
            if not cls_dir.exists():
                continue
            for p in sorted(cls_dir.iterdir()):
                if not (p.is_file() and p.suffix.lower() in IMAGE_EXTS):
                    continue
                if p.name in seen_names:
                    continue
                seen_names.add(p.name)

                meta = None
                for k, v in extracted_meta.items():
                    if Path(k).name == p.name:
                        meta = v
                        break
                src_group = meta["source_group"] if meta else f"home_{cls.lower()}"
                clip_group = meta["clip_group"] if meta else infer_clip_group(p.name, src_group)
                occ_tag = (meta.get("occlusion_tag") if meta else None) or infer_occlusion_tag(p.name)
                items.append({
                    "src_path": p,
                    "label": cls,
                    "source_group": src_group,
                    "clip_group": clip_group,
                    "occlusion_tag": occ_tag,
                    "domain": "new",
                    "dhash_hex": meta.get("dhash") if meta else None,
                    "width": meta.get("width") if meta else None,
                    "height": meta.get("height") if meta else None,
                    "luma_mean": meta.get("luma_mean") if meta else None,
                })
    return items


def collect_legacy_items(train_dir: Path, legacy_meta: dict[str, dict]) -> list[dict]:
    legacy_dir = train_dir / "data" / "curated_legacy"
    if not legacy_dir.exists():
        return []
    items: list[dict] = []
    for cls in CLASS_NAMES:
        cls_dir = legacy_dir / cls
        if not cls_dir.exists():
            continue
        for p in sorted(cls_dir.iterdir()):
            if not (p.is_file() and p.suffix.lower() in IMAGE_EXTS):
                continue
            rel = str(p.relative_to(train_dir)).replace("\\", "/")
            meta = legacy_meta.get(rel, {})
            src_group = meta.get("source_group", "legacy")
            clip_group = meta.get("clip_group", infer_clip_group(p.name, src_group))
            items.append({
                "src_path": p,
                "label": cls,
                "source_group": src_group,
                "clip_group": clip_group,
                "occlusion_tag": "clean",
                "domain": "legacy",
                "dhash_hex": meta.get("dhash"),
                "width": meta.get("width"),
                "height": meta.get("height"),
                "luma_mean": meta.get("luma_mean"),
            })
    return items


def assign_group_splits(
    items: list[dict],
    val_ratio: float,
    home_test_ratio: float,
    seed: int,
) -> dict[str, str]:
    """Assign each unique clip_group to train / val / home_test without cross-split leakage."""
    rng = random.Random(seed)
    group_info: dict[str, dict] = {}
    for it in items:
        g = it["clip_group"]
        if g not in group_info:
            group_info[g] = {"domain": it["domain"], "labels": Counter(), "occ": 0, "total": 0}
        group_info[g]["labels"][it["label"]] += 1
        group_info[g]["total"] += 1
        if is_occluded_tag(it.get("occlusion_tag", "clean")):
            group_info[g]["occ"] += 1

    # Stratify clip groups by (domain, majority_label, is_occluded) so occluded clips appear in train & val
    buckets: dict[tuple[str, str, int], list[str]] = defaultdict(list)
    for g, info in group_info.items():
        maj_label = info["labels"].most_common(1)[0][0]
        is_occ = 1 if (info["occ"] * 2 >= info["total"]) else 0
        buckets[(info["domain"], maj_label, is_occ)].append(g)

    group_to_split: dict[str, str] = {}
    for (domain, maj_label, is_occ), groups in sorted(buckets.items()):
        rng.shuffle(groups)
        n = len(groups)
        if n == 1:
            occ_str = "occluded" if is_occ else "clean"
            print(f"[WARN] Chỉ có 1 clip_group cho ({domain}, {maj_label}, {occ_str}) -> giữ ở train.")
            group_to_split[groups[0]] = "train"
            continue

        n_test = 0
        if domain == "new" and home_test_ratio > 0 and n >= 5:
            n_test = max(1, int(round(n * home_test_ratio)))
        n_val = max(1, int(round(n * val_ratio)))
        if n_val + n_test >= n:
            n_test = 0
            n_val = max(1, n // 4)

        for idx, g in enumerate(groups):
            if idx < n_test:
                group_to_split[g] = "home_test"
            elif idx < n_test + n_val:
                group_to_split[g] = "val"
            else:
                group_to_split[g] = "train"

    return group_to_split


def compute_sample_weights(rows: list[dict]) -> None:
    """Assign balanced sampling weights across (label, domain_bucket, occ_bucket) for WeightedRandomSampler."""
    train_rows = [r for r in rows if r["split"] == "train"]
    if not train_rows:
        return

    def _bucket(r: dict) -> tuple[str, str, str]:
        dom = "new" if str(r["source_group"]).startswith("home_") or r["source_group"] == "video_sample" else "legacy"
        occ = "occ" if is_occluded_tag(r.get("occlusion_tag", "clean")) else "clean"
        return (r["label"], dom, occ)

    counts = Counter(_bucket(r) for r in train_rows)
    total = len(train_rows)
    n_buckets = max(1, len(counts))
    for r in rows:
        if r["split"] != "train":
            r["weight"] = 1.0
            continue
        b_cnt = counts[_bucket(r)]
        # Inverse bucket frequency, smoothed with sqrt to avoid extreme weight spikes on tiny buckets
        w = math.sqrt((total / n_buckets) / max(1, b_cnt))
        r["weight"] = round(float(min(4.0, max(0.35, w))), 4)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build leak-free train/val/home_test dataset and zip for Colab.")
    parser.add_argument("--version", default="v1", help="Dataset version tag (e.g. v1, v2).")
    parser.add_argument("--val-ratio", type=float, default=0.18)
    parser.add_argument("--home-test-ratio", type=float, default=0.12)
    parser.add_argument("--no-legacy", action="store_true", help="Exclude curated legacy dataset.")
    parser.add_argument("--dedup-cross-dist", type=int, default=3, help="Drop val/test items with dHash<=dist to train.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-zip", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()

    extracted_meta = load_csv_map(TRAIN_FINAL_DIR / "data" / "extracted_manifest.csv", "crop_path")
    legacy_meta = load_csv_map(TRAIN_FINAL_DIR / "data" / "legacy_manifest.csv", "crop_path")

    items = collect_new_items(TRAIN_FINAL_DIR, extracted_meta)
    if not args.no_legacy:
        items.extend(collect_legacy_items(TRAIN_FINAL_DIR, legacy_meta))

    if args.smoke:
        by_cls = defaultdict(list)
        for it in items:
            by_cls[it["label"]].append(it)
        items = by_cls["Non_Uniform"][:25] + by_cls["Uniform"][:25]

    if not items:
        raise SystemExit("Không tìm thấy dữ liệu đầu vào (extracted_new / review_queue / curated_legacy).")

    # Fill missing image stats & dHash
    for it in items:
        if it["dhash_hex"] is None or it["width"] is None:
            bgr = imread_unicode(it["src_path"])
            if bgr is None:
                continue
            st = image_stats_bgr(bgr)
            it["width"] = st["width"]
            it["height"] = st["height"]
            it["luma_mean"] = st["luma_mean"]
            it["dhash_int"] = compute_dhash(bgr)
            it["dhash_hex"] = dhash_hex(it["dhash_int"])
        else:
            it["dhash_int"] = int(it["dhash_hex"], 16)

    items = [it for it in items if "dhash_int" in it]
    group_to_split = assign_group_splits(items, args.val_ratio, args.home_test_ratio, args.seed)

    # Cross-split near-duplicate guard
    train_hashes = [it["dhash_int"] for it in items if group_to_split[it["clip_group"]] == "train"]
    kept_items = []
    dropped_dups = 0
    for it in items:
        sp = group_to_split[it["clip_group"]]
        if sp != "train" and any(hamming_dist(it["dhash_int"], th) <= args.dedup_cross_dist for th in train_hashes):
            dropped_dups += 1
            continue
        it["split"] = sp
        kept_items.append(it)

    ds_dir = TRAIN_FINAL_DIR / "data" / f"dataset_{args.version}"
    safe_rmtree(ds_dir)

    splits_present = sorted({it["split"] for it in kept_items})
    for sp in splits_present:
        for cls in CLASS_NAMES:
            (ds_dir / sp / cls).mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    for idx, it in enumerate(kept_items):
        cls = it["label"]
        sp = it["split"]
        out_name = f"{idx:06d}_{it['src_path'].name}"
        dest = ds_dir / sp / cls / out_name
        shutil.copy2(it["src_path"], dest)
        rows.append({
            "rel_path": f"{sp}/{cls}/{out_name}",
            "split": sp,
            "label": cls,
            "target": CLASS_NAMES.index(cls),
            "source_group": it["source_group"],
            "clip_group": it["clip_group"],
            "occlusion_tag": it.get("occlusion_tag", "clean"),
            "is_hard": 0,
            "weight": 1.0,
            "width": it["width"],
            "height": it["height"],
            "luma_mean": it["luma_mean"],
            "dhash": it["dhash_hex"],
        })

    compute_sample_weights(rows)
    meta_csv = ds_dir / "metadata_split.csv"
    with open(meta_csv, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SPLIT_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Dataset built at: {ds_dir} (cross-split near-dups removed: {dropped_dups})")
    summary = Counter((r["split"], r["label"]) for r in rows)
    occ_summary = Counter((r["split"], is_occluded_tag(r["occlusion_tag"])) for r in rows)
    for sp in splits_present:
        nu = summary[(sp, "Non_Uniform")]
        u = summary[(sp, "Uniform")]
        n_occ = occ_summary[(sp, True)]
        n_clean = occ_summary[(sp, False)]
        print(f"  {sp:10s}: total={nu+u:4d} (Non_Uniform={nu:4d}, Uniform={u:4d} | clean={n_clean:4d}, occluded={n_occ:4d})")

    if not args.no_zip:
        zip_path = TRAIN_FINAL_DIR / f"dataset_{args.version}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for p in sorted(ds_dir.rglob("*")):
                if p.is_file():
                    zf.write(p, arcname=f"dataset_{args.version}/{p.relative_to(ds_dir).as_posix()}")
        size_mb = zip_path.stat().st_size / (1024 * 1024)
        print(f"Packaged zip for Colab: {zip_path} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
