"""
Stage 3 (Round 1 -> Round 2): Hard Sample Mining & Confident-Learning Noise Audit.

Inputs:
- predictions_for_mining.csv exported by 04_train_colab.ipynb after Round 1
- metadata_split.csv from dataset_v1
- Optional: --mine-dev-videos (e.g. videos_raw/ or video_sample/, NEVER evaluation/videos/)
  to extract +-1s neighbor frames around track errors using Round-1 checkpoint.

Outputs:
1. mining_review/01_suspect_mislabeled/{Non_Uniform,Uniform}/ (check & move/delete bad labels!)
2. mining_review/02_hard_samples_preview/{Non_Uniform,Uniform}/ (confirmed hard boundary cases)
3. With --build-v2: builds dataset_v2 + dataset_v2.zip with cleaned labels and capped hard-sample weights.

Usage:
    py -3.12 train_final_version/05_mine_hard_samples.py --predictions train_final_version/runs/v1/predictions_for_mining.csv
    py -3.12 train_final_version/05_mine_hard_samples.py --predictions train_final_version/runs/v1/predictions_for_mining.csv --build-v2
"""
from __future__ import annotations

import argparse
import csv
import shutil
import sys
import zipfile
from collections import Counter
from pathlib import Path

from crop_utils import CLASS_NAMES, FINAL_SYSTEM_DIR, IMAGE_EXTS, TRAIN_FINAL_DIR, is_occluded_tag, safe_rmtree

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


def load_csv(path: Path) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def create_mining_queues(
    ds_v1_dir: Path,
    preds_rows: list[dict],
    review_dir: Path,
    suspect_conf: float = 0.85,
    top_hard_frac: float = 0.15,
) -> tuple[set[str], set[str]]:
    safe_rmtree(review_dir)
    suspect_dir = review_dir / "01_suspect_mislabeled"
    hard_dir = review_dir / "02_hard_samples_preview"
    for d in (suspect_dir, hard_dir):
        for cls in CLASS_NAMES:
            (d / cls).mkdir(parents=True, exist_ok=True)

    train_preds = [r for r in preds_rows if r.get("split", "train") == "train"]
    train_preds.sort(key=lambda r: float(r.get("loss", 0.0)), reverse=True)

    suspect_paths: set[str] = set()
    hard_paths: set[str] = set()
    hard_budget = max(10, int(len(train_preds) * top_hard_frac))
    report_rows = []

    for r in train_preds:
        rel_path = r["rel_path"]
        true_lbl = r["true_label"]
        p_u = float(r["p_uniform"])
        t_pu = float(r.get("teacher_p_uniform", p_u))
        loss = float(r.get("loss", 0.0))

        student_wrong = (p_u >= 0.5 and true_lbl == "Non_Uniform") or (p_u < 0.5 and true_lbl == "Uniform")
        teacher_wrong = (t_pu >= 0.5 and true_lbl == "Non_Uniform") or (t_pu < 0.5 and true_lbl == "Uniform")
        student_conf = p_u if p_u >= 0.5 else 1.0 - p_u
        teacher_conf = t_pu if t_pu >= 0.5 else 1.0 - t_pu

        src_file = ds_v1_dir / rel_path
        if not src_file.exists():
            continue

        # Confident learning heuristic: both student and teacher strongly predict opposite class
        if student_wrong and teacher_wrong and student_conf >= suspect_conf and teacher_conf >= suspect_conf:
            suspect_paths.add(rel_path)
            shutil.copy2(src_file, suspect_dir / true_lbl / src_file.name)
            bucket = "suspect_mislabeled"
        elif len(hard_paths) < hard_budget and (student_wrong or (0.25 <= p_u <= 0.75) or (student_wrong != teacher_wrong)):
            hard_paths.add(rel_path)
            shutil.copy2(src_file, hard_dir / true_lbl / src_file.name)
            bucket = "hard_sample"
        else:
            continue

        report_rows.append({
            "rel_path": rel_path,
            "true_label": true_lbl,
            "occlusion_tag": r.get("occlusion_tag", "clean"),
            "p_uniform": round(p_u, 4),
            "teacher_p_uniform": round(t_pu, 4),
            "loss": round(loss, 4),
            "bucket": bucket,
        })

    with open(review_dir / "mining_candidates.csv", "w", encoding="utf-8-sig", newline="") as f:
        if report_rows:
            w = csv.DictWriter(f, fieldnames=list(report_rows[0].keys()))
            w.writeheader()
            w.writerows(report_rows)

    hard_occ_cnt = sum(1 for rr in report_rows if rr["bucket"] == "hard_sample" and is_occluded_tag(rr.get("occlusion_tag")))
    suspect_occ_cnt = sum(1 for rr in report_rows if rr["bucket"] == "suspect_mislabeled" and is_occluded_tag(rr.get("occlusion_tag")))
    print(f"Mining hoàn tất trên {len(train_preds)} mẫu train:")
    print(f"  - Nghi sai nhãn (cần kiểm tra): {len(suspect_paths)} (occluded={suspect_occ_cnt}) -> {suspect_dir}")
    print(f"  - Hard samples đúng nhãn (sẽ tăng trọng số ở Vòng 2): {len(hard_paths)} (occluded={hard_occ_cnt}) -> {hard_dir}")
    return suspect_paths, hard_paths


def build_v2_dataset(
    ds_v1_dir: Path,
    ds_v2_dir: Path,
    review_dir: Path,
    hard_paths: set[str],
    hard_multiplier: float = 2.5,
) -> None:
    meta_v1 = load_csv(ds_v1_dir / "metadata_split.csv")

    # Detect user edits inside mining_review/01_suspect_mislabeled/{Non_Uniform,Uniform}
    suspect_dir = review_dir / "01_suspect_mislabeled"
    reassigned: dict[str, str] = {}
    if suspect_dir.exists():
        for cls in CLASS_NAMES:
            for p in (suspect_dir / cls).glob("*"):
                if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                    reassigned[p.name] = cls

    # Identify items originally flagged as suspect_mislabeled
    mining_csv = review_dir / "mining_candidates.csv"
    original_suspect_names: set[str] = set()
    if mining_csv.exists():
        for r in load_csv(mining_csv):
            if r["bucket"] == "suspect_mislabeled":
                original_suspect_names.add(Path(r["rel_path"]).name)

    safe_rmtree(ds_v2_dir)

    splits = sorted({r["split"] for r in meta_v1})
    for sp in splits:
        for cls in CLASS_NAMES:
            (ds_v2_dir / sp / cls).mkdir(parents=True, exist_ok=True)

    new_rows = []
    fixed_labels = 0
    deleted_noise = 0

    for r in meta_v1:
        old_rel = r["rel_path"]
        fname = Path(old_rel).name
        src_file = ds_v1_dir / old_rel
        if not src_file.exists():
            continue

        label = r["label"]
        if fname in original_suspect_names:
            if fname not in reassigned:
                # User deleted noisy image from suspect folder -> exclude from v2
                deleted_noise += 1
                continue
            if reassigned[fname] != label:
                label = reassigned[fname]
                fixed_labels += 1

        sp = r["split"]
        new_rel = f"{sp}/{label}/{fname}"
        shutil.copy2(src_file, ds_v2_dir / new_rel)

        is_hard = 1 if (sp == "train" and old_rel in hard_paths) else 0
        base_w = float(r.get("weight", 1.0))
        weight = round(min(6.0, base_w * hard_multiplier), 4) if is_hard else base_w

        row = dict(r)
        row["rel_path"] = new_rel
        row["label"] = label
        row["target"] = CLASS_NAMES.index(label)
        row["occlusion_tag"] = r.get("occlusion_tag", "clean") or "clean"
        row["is_hard"] = is_hard
        row["weight"] = weight
        new_rows.append(row)

    # Cap total hard weight share <= 25% of train sampling mass to prevent overfitting
    train_rows = [r for r in new_rows if r["split"] == "train"]
    hard_mass = sum(float(r["weight"]) for r in train_rows if int(r["is_hard"]) == 1)
    easy_mass = sum(float(r["weight"]) for r in train_rows if int(r["is_hard"]) == 0)
    if hard_mass > 0 and easy_mass > 0:
        max_hard_mass = 0.25 * (hard_mass + easy_mass)
        if hard_mass > max_hard_mass:
            scale = (easy_mass / 3.0) / hard_mass
            for r in train_rows:
                if int(r["is_hard"]) == 1:
                    r["weight"] = round(max(1.0, float(r["weight"]) * scale), 4)

    with open(ds_v2_dir / "metadata_split.csv", "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SPLIT_FIELDS)
        writer.writeheader()
        writer.writerows(new_rows)

    zip_path = TRAIN_FINAL_DIR / f"{ds_v2_dir.name}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(ds_v2_dir.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=f"{ds_v2_dir.name}/{p.relative_to(ds_v2_dir).as_posix()}")

    print(f"\nĐã build dataset_v2 tại: {ds_v2_dir}")
    print(f"  - Nhãn đã sửa: {fixed_labels} | Mẫu nhiễu đã loại: {deleted_noise}")
    print(f"  - Tổng mẫu: {len(new_rows)} (train hard={sum(int(r['is_hard']) for r in train_rows)})")
    print(f"  - File zip Colab: {zip_path} ({zip_path.stat().st_size / (1024*1024):.1f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Hard sample mining and label noise audit for Round 2.")
    parser.add_argument("--predictions", type=Path, required=True, help="Path to predictions_for_mining.csv")
    parser.add_argument("--dataset-v1", type=Path, default=TRAIN_FINAL_DIR / "data" / "dataset_v1")
    parser.add_argument("--dataset-v2", type=Path, default=TRAIN_FINAL_DIR / "data" / "dataset_v2")
    parser.add_argument("--review-dir", type=Path, default=TRAIN_FINAL_DIR / "mining_review")
    parser.add_argument("--suspect-conf", type=float, default=0.85)
    parser.add_argument("--top-hard-frac", type=float, default=0.15)
    parser.add_argument("--hard-multiplier", type=float, default=2.5)
    parser.add_argument("--build-v2", action="store_true", help="Package dataset_v2.zip after reviewing suspects.")
    args = parser.parse_args()

    if not args.predictions.exists():
        raise SystemExit(f"Không tìm thấy {args.predictions}")
    if not args.dataset_v1.exists():
        raise SystemExit(f"Không tìm thấy {args.dataset_v1}")

    preds = load_csv(args.predictions)
    if not args.build_v2:
        create_mining_queues(args.dataset_v1, preds, args.review_dir, args.suspect_conf, args.top_hard_frac)
        print("\nHãy kiểm tra folder 01_suspect_mislabeled/: kéo ảnh sai lớp sang thư mục đúng hoặc xóa ảnh nhãn nhiễu.")
        print("Sau đó chạy lại lệnh với cờ `--build-v2` để đóng gói `dataset_v2.zip`.")
    else:
        mining_csv = args.review_dir / "mining_candidates.csv"
        if not mining_csv.exists():
            _, hard_paths = create_mining_queues(args.dataset_v1, preds, args.review_dir, args.suspect_conf, args.top_hard_frac)
        else:
            hard_paths = {r["rel_path"] for r in load_csv(mining_csv) if r["bucket"] == "hard_sample"}
        build_v2_dataset(args.dataset_v1, args.dataset_v2, args.review_dir, hard_paths, args.hard_multiplier)


if __name__ == "__main__":
    main()
