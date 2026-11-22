"""
Stage 2: Pre-label newly extracted crops and build a fast human review queue.

Uses existing ver1 + ver2 checkpoints (or Round-1 checkpoint if provided) to flag:
- Uncertain predictions (0.25 <= p_uniform <= 0.75)
- Disagreements between ver1 and ver2
- Conflicts where model strongly disagrees with folder label (catches background bystanders!)

Outputs under train_final_version/review_queue/:
- 01_CHECK_CONFLICTS_AND_UNCERTAIN/{Non_Uniform,Uniform}/  (review these FIRST!)
- 02_HIGH_CONFIDENCE_OK/{Non_Uniform,Uniform}/             (spot-check sample)
- review_manifest.csv

After reviewing (dragging mislabeled files or deleting bad crops), run 03_build_dataset.py.

Usage:
    py -3.12 train_final_version/02_prelabel_review.py --smoke
    py -3.12 train_final_version/02_prelabel_review.py
"""
from __future__ import annotations

import argparse
import csv
import shutil
import sys
from pathlib import Path

import numpy as np
import torch

from crop_utils import (
    CLASS_NAMES,
    FINAL_SYSTEM_DIR,
    IMAGE_EXTS,
    TRAIN_FINAL_DIR,
    imread_unicode,
    safe_rmtree,
)

if str(FINAL_SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(FINAL_SYSTEM_DIR))

from ai.classifier import Classifier  # noqa: E402
from ai.my_utils import Utils  # noqa: E402


@torch.no_grad()
def infer_probs(ckpt_path: Path, paths: list[Path], batch_size: int = 32) -> np.ndarray:
    clf = Classifier(str(ckpt_path), num_class=len(CLASS_NAMES), labels=list(CLASS_NAMES))
    out = []
    for start in range(0, len(paths), batch_size):
        tensors = []
        for p in paths[start : start + batch_size]:
            bgr = imread_unicode(p)
            if bgr is None:
                bgr = np.zeros((224, 224, 3), dtype=np.uint8)
            tensors.append(Utils.preprocess(bgr, 224))
        batch = torch.cat(tensors, dim=0).to(clf.device)  # [B, 3, 224, 224]
        logits = clf.model(batch)  # [B, 2]
        out.append(torch.softmax(logits, dim=1)[:, 1].cpu().numpy())  # [B]
    return np.concatenate(out, axis=0) if out else np.array([], dtype=np.float32)


def main() -> None:
    parser = argparse.ArgumentParser(description="Pre-label extracted crops and create human review queue.")
    parser.add_argument("--extracted-dir", type=Path, default=TRAIN_FINAL_DIR / "data" / "extracted_new")
    parser.add_argument("--review-dir", type=Path, default=TRAIN_FINAL_DIR / "review_queue")
    parser.add_argument("--model-a", type=Path, default=FINAL_SYSTEM_DIR / "models" / "kd_student_seed42_best_ver1.pt")
    parser.add_argument("--model-b", type=Path, default=FINAL_SYSTEM_DIR / "models" / "kd_student_seed42_best_ver2.pt")
    parser.add_argument("--low-uncert", type=float, default=0.25)
    parser.add_argument("--high-uncert", type=float, default=0.75)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()

    if not args.extracted_dir.exists():
        raise SystemExit(f"Không thấy `{args.extracted_dir}`. Hãy chạy `01_extract_crops.py` trước.")

    items: list[tuple[Path, str]] = []
    for sub in sorted(args.extracted_dir.iterdir()):
        if not sub.is_dir():
            continue
        files = sorted(p for p in sub.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
        if args.smoke:
            files = files[:8]
        for p in files:
            items.append((p, sub.name))

    if not items:
        raise SystemExit(f"Không có ảnh nào trong `{args.extracted_dir}`.")

    paths = [p for p, _ in items]
    p_a = infer_probs(args.model_a, paths)
    p_b = infer_probs(args.model_b, paths) if args.model_b.exists() else p_a

    safe_rmtree(args.review_dir)

    q_check = args.review_dir / "01_CHECK_CONFLICTS_AND_UNCERTAIN"
    q_ok = args.review_dir / "02_HIGH_CONFIDENCE_OK"
    for root in (q_check, q_ok):
        for cls in CLASS_NAMES:
            (root / cls).mkdir(parents=True, exist_ok=True)

    rows = []
    counts = {"check": 0, "ok": 0}
    for i, (src_path, folder_label) in enumerate(items):
        pa, pb = float(p_a[i]), float(p_b[i])
        p_mean = 0.5 * (pa + pb)
        pred_a = "Uniform" if pa >= 0.5 else "Non_Uniform"
        pred_b = "Uniform" if pb >= 0.5 else "Non_Uniform"

        is_unlabeled = folder_label not in CLASS_NAMES
        suggested_label = ("Uniform" if p_mean >= 0.5 else "Non_Uniform") if is_unlabeled else folder_label

        is_uncertain = args.low_uncert <= p_mean <= args.high_uncert
        disagree_ab = pred_a != pred_b
        conflict_folder = (not is_unlabeled) and (pred_a != folder_label or pred_b != folder_label)

        need_check = is_unlabeled or is_uncertain or disagree_ab or conflict_folder
        bucket = q_check if need_check else q_ok
        counts["check" if need_check else "ok"] += 1

        dest = bucket / suggested_label / src_path.name
        shutil.copy2(src_path, dest)
        rows.append({
            "filename": src_path.name,
            "folder_label": folder_label,
            "suggested_label": suggested_label,
            "p_model_a": round(pa, 4),
            "p_model_b": round(pb, 4),
            "need_check": int(need_check),
            "reason": ";".join(
                r for r, flag in (
                    ("unlabeled", is_unlabeled),
                    ("uncertain", is_uncertain),
                    ("model_disagree", disagree_ab),
                    ("conflict_with_folder", conflict_folder),
                ) if flag
            ) or "ok",
            "review_path": str(dest.relative_to(TRAIN_FINAL_DIR)).replace("\\", "/"),
        })

    manifest = args.review_dir / "review_manifest.csv"
    with open(manifest, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Đã tạo review_queue tại: {args.review_dir}")
    print(f"  - Cần duyệt kỹ (01_CHECK_CONFLICTS_AND_UNCERTAIN): {counts['check']} ảnh")
    print(f"  - Tự tin cao / khớp nhãn (02_HIGH_CONFIDENCE_OK): {counts['ok']} ảnh")
    print("Hãy mở folder 01_CHECK... bằng Windows Explorer (Extra large icons),")
    print("kéo ảnh sai sang lớp đúng hoặc xóa ảnh rác/người lạ đi ngang, rồi chạy 03_build_dataset.py.")


if __name__ == "__main__":
    main()
