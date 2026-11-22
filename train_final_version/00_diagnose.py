"""
Stage 0: Diagnose current uniform checkpoints and audit legacy Dataset_train_uniform_final.

Outputs:
- train_final_version/reports/diagnose_report.md
- train_final_version/reports/error_sheets/ver1_U_to_NU.jpg
- train_final_version/reports/error_sheets/ver1_NU_to_U.jpg

Usage:
    py -3.12 train_final_version/00_diagnose.py --smoke
    py -3.12 train_final_version/00_diagnose.py
"""
from __future__ import annotations

import argparse
import glob
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw

from crop_utils import (
    CLASS_NAMES,
    FINAL_SYSTEM_DIR,
    IMAGE_EXTS,
    REPO_ROOT,
    TRAIN_FINAL_DIR,
    compute_dhash,
    hamming_dist,
    imread_unicode,
)

if str(FINAL_SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(FINAL_SYSTEM_DIR))

from ai.classifier import Classifier  # noqa: E402
from ai.my_utils import Utils  # noqa: E402


def classify_prefix(bn: str) -> str:
    if bn.startswith("dp_goc"):
        return "dp_goc"
    if bn.startswith("dp_"):
        return "dp_other"
    if bn.startswith("campus_images"):
        return "campus_images"
    if bn.startswith("bosung_"):
        parts = bn.split("_")
        return "_".join(parts[:2]) if len(parts) >= 2 else "bosung"
    if re.match(r"^\d{8}_", bn):
        return "date_" + bn[:8]
    if bn.lower().startswith("non"):
        return bn.split("_")[0]
    if bn.startswith("pexels"):
        return "pexels"
    return bn.split("_")[0]


def clip_group_from_name(bn: str) -> str:
    """Group sequential frame crops (e.g. 20260112_094844_p01.jpg -> 20260112_094844)."""
    stem = Path(bn).stem
    m = re.match(r"^(.+?)_p\d+$", stem)
    return m.group(1) if m else stem


def audit_legacy_dataset(legacy_root: Path, smoke: bool = False) -> tuple[list[str], dict]:
    if not legacy_root.exists():
        return [f"Không tìm thấy `{legacy_root}` (bỏ qua phần kiểm tra dataset cũ)."], {}

    lines = ["## 1. Kiểm tra `Dataset_train_uniform_final`", ""]
    lines.append("| Split / Class | Số ảnh | File rác (non-img) | Width med | Height med | W/H med | Bright med | Top sources |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---|")

    split_groups: dict[str, set[str]] = defaultdict(set)
    summary = {}
    sample_cap = 20 if smoke else 250

    for split in ("train", "val", "test"):
        for cls in CLASS_NAMES:
            folder = legacy_root / split / cls
            if not folder.exists():
                continue
            all_paths = sorted(folder.iterdir())
            img_paths = [p for p in all_paths if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
            non_imgs = [p.name for p in all_paths if not (p.is_file() and p.suffix.lower() in IMAGE_EXTS)]

            src_counter: Counter[str] = Counter()
            for p in img_paths:
                src_counter[classify_prefix(p.name)] += 1
                split_groups[split].add(clip_group_from_name(p.name))

            ws, hs, whs, brs = [], [], [], []
            step = max(1, len(img_paths) // sample_cap) if img_paths else 1
            for p in img_paths[::step][:sample_cap]:
                try:
                    with Image.open(p) as im:
                        w, h = im.size
                        arr = np.asarray(im.convert("RGB").resize((64, 64)), dtype=np.float32)
                        ws.append(w)
                        hs.append(h)
                        whs.append(w / max(1, h))
                        brs.append(float(arr.mean()))
                except Exception:
                    continue

            top_src = ", ".join(f"{k}:{v}" for k, v in src_counter.most_common(4))
            lines.append(
                f"| `{split}/{cls}` | {len(img_paths)} | {len(non_imgs)} ({', '.join(non_imgs[:2]) or '-'}) | "
                f"{np.median(ws):.0f} | {np.median(hs):.0f} | {np.median(whs):.2f} | {np.median(brs):.1f} | {top_src} |"
            )
            summary[f"{split}/{cls}"] = {
                "n_images": len(img_paths),
                "non_images": non_imgs,
                "w_med": float(np.median(ws)) if ws else 0.0,
                "h_med": float(np.median(hs)) if hs else 0.0,
                "bright_med": float(np.median(brs)) if brs else 0.0,
                "sources": dict(src_counter),
            }

    lines.append("")
    tr_val_overlap = len(split_groups["train"] & split_groups["val"])
    tr_test_overlap = len(split_groups["train"] & split_groups["test"])
    lines.append(
        f"- **Kiểm tra rò rỉ prefix/clip**: `train ∩ val = {tr_val_overlap}` | `train ∩ test = {tr_test_overlap}` "
        "(lưu ý các chuỗi frame `bosung_*` và `campus_images_*` vẫn nằm rải cả 3 split)."
    )
    lines.append("")
    return lines, summary


@torch.no_grad()
def predict_paths(model_path: Path, items: list[tuple[Path, int]], batch_size: int = 32) -> np.ndarray:
    clf = Classifier(str(model_path), num_class=len(CLASS_NAMES), labels=list(CLASS_NAMES))
    probs_all = []
    for start in range(0, len(items), batch_size):
        tensors = []
        for p, _ in items[start : start + batch_size]:
            bgr = imread_unicode(p)
            if bgr is None:
                bgr = np.zeros((224, 224, 3), dtype=np.uint8)
            tensors.append(Utils.preprocess(bgr, 224))
        batch = torch.cat(tensors, dim=0).to(clf.device)  # [B, 3, 224, 224]
        logits = clf.model(batch)  # [B, 2]
        probs = torch.softmax(logits, dim=1).cpu().numpy()  # [B, 2]
        probs_all.append(probs)
    return np.concatenate(probs_all, axis=0)


def save_error_sheet(items_with_scores: list[tuple[float, Path]], title: str, out_path: Path, max_items: int = 12) -> None:
    if not items_with_scores:
        return
    picks = items_with_scores[:max_items]
    cols = min(6, len(picks))
    rows = (len(picks) + cols - 1) // cols
    w, h = 200, 210
    canvas = Image.new("RGB", (w * cols, h * rows), (24, 24, 24))
    draw = ImageDraw.Draw(canvas)
    for idx, (score, path) in enumerate(picks):
        try:
            im = Image.open(path).convert("RGB").resize((w, h - 22))
        except Exception:
            continue
        x, y = (idx % cols) * w, (idx // cols) * h
        canvas.paste(im, (x, y + 22))
        draw.rectangle([x, y, x + w, y + 22], fill=(0, 0, 0))
        draw.text((x + 4, y + 4), f"{title} pU={score:.2f} {path.stem[-10:]}", fill=(255, 220, 90))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def audit_eval_checkpoints(eval_dir: Path, reports_dir: Path, smoke: bool = False) -> list[str]:
    if not eval_dir.exists():
        return [f"Không tìm thấy tập crop đánh giá `{eval_dir}`."]

    items: list[tuple[Path, int]] = []
    for idx, cls in enumerate(CLASS_NAMES):
        cls_files = sorted(p for p in (eval_dir / cls).glob("*") if p.suffix.lower() in IMAGE_EXTS)
        if smoke:
            cls_files = cls_files[:4]
        items.extend((p, idx) for p in cls_files)

    if not items:
        return [f"Không có ảnh nào trong `{eval_dir}`."]

    models_dir = FINAL_SYSTEM_DIR / "models"
    ckpts = sorted(models_dir.glob("kd_student*.pt"))
    if not ckpts:
        return [f"Không tìm thấy checkpoint `kd_student*.pt` trong `{models_dir}`."]

    targets = np.array([y for _, y in items])
    lines = ["## 2. Đánh giá các checkpoint hiện tại trên tập crop video thật", ""]
    lines.append(f"Tổng số crop: `{len(items)}` (`Non_Uniform={(targets == 0).sum()}`, `Uniform={(targets == 1).sum()}`).")
    lines.append("")
    lines.append("| Checkpoint | Thr | Acc | Recall NU | Recall U | Macro F1 | NU→U (lọt VP) | U→NU (báo oan) |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")

    ver1_probs = None
    for ckpt in ckpts:
        probs = predict_paths(ckpt, items)
        p_u = probs[:, 1]
        if "ver1" in ckpt.name or ver1_probs is None:
            ver1_probs = p_u
        for thr in (0.5, 0.7):
            preds = (p_u >= thr).astype(int)
            acc = float((preds == targets).mean())
            nu_mask = targets == 0
            u_mask = targets == 1
            rec_nu = float((preds[nu_mask] == 0).mean()) if nu_mask.any() else 0.0
            rec_u = float((preds[u_mask] == 1).mean()) if u_mask.any() else 0.0
            f1s = []
            for c in (0, 1):
                tp = int(((preds == c) & (targets == c)).sum())
                fp = int(((preds == c) & (targets != c)).sum())
                fn = int(((preds != c) & (targets == c)).sum())
                f1s.append((2 * tp) / max(1, 2 * tp + fp + fn))
            macro_f1 = float(np.mean(f1s))
            nu_to_u = int(((targets == 0) & (preds == 1)).sum())
            u_to_nu = int(((targets == 1) & (preds == 0)).sum())
            lines.append(
                f"| `{ckpt.name}` | {thr:.1f} | {acc:.3f} | {rec_nu:.3f} | {rec_u:.3f} | {macro_f1:.3f} | "
                f"{nu_to_u}/{int(nu_mask.sum())} | {u_to_nu}/{int(u_mask.sum())} |"
            )

    if ver1_probs is not None:
        u_to_nu_list = sorted(
            [(float(ver1_probs[i]), items[i][0]) for i in range(len(items)) if targets[i] == 1 and ver1_probs[i] < 0.5],
            key=lambda x: x[0],
        )
        nu_to_u_list = sorted(
            [(float(ver1_probs[i]), items[i][0]) for i in range(len(items)) if targets[i] == 0 and ver1_probs[i] >= 0.5],
            key=lambda x: -x[0],
        )
        sheets_dir = reports_dir / "error_sheets"
        save_error_sheet(u_to_nu_list, "U->NU", sheets_dir / "ver1_U_to_NU.jpg")
        save_error_sheet(nu_to_u_list, "NU->U", sheets_dir / "ver1_NU_to_U.jpg")
        lines.append("")
        lines.append(f"- Đã xuất bảng ảnh sai nặng nhất của `ver1` vào `{sheets_dir.relative_to(REPO_ROOT)}/`.")

    # Quick dHash near-duplicate rate check inside eval
    hashes_u = [compute_dhash(p) for p, y in items if y == 1]
    near_dups = 0
    for i in range(len(hashes_u)):
        for j in range(i + 1, len(hashes_u)):
            if hamming_dist(hashes_u[i], hashes_u[j]) <= 4:
                near_dups += 1
                break
    lines.append(f"- Độ trùng lặp frame liên tiếp trong `eval/Uniform` (dHash<=4): `{near_dups}/{len(hashes_u)}`.")
    lines.append("")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description="Diagnose current uniform classifier and dataset quality.")
    parser.add_argument("--smoke", action="store_true", help="Fast smoke test on a tiny subset.")
    parser.add_argument(
        "--legacy-dir",
        type=Path,
        default=REPO_ROOT / "Training" / "workspace_training_09252026" / "Dataset_train_uniform_final",
    )
    parser.add_argument(
        "--eval-dir",
        type=Path,
        default=FINAL_SYSTEM_DIR / "evaluation" / "outputs" / "datasets" / "uniform",
    )
    args = parser.parse_args()

    reports_dir = TRAIN_FINAL_DIR / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    report = ["# Báo Cáo Chẩn Đoán Model Đồng Phục", ""]
    if args.smoke:
        report.append("> **Chế độ SMOKE TEST** (mẫu nhỏ để kiểm tra script).")
        report.append("")

    legacy_lines, _ = audit_legacy_dataset(args.legacy_dir, smoke=args.smoke)
    report.extend(legacy_lines)
    report.extend(audit_eval_checkpoints(args.eval_dir, reports_dir, smoke=args.smoke))

    report.extend([
        "## 3. Kết luận chẩn đoán & Hướng khắc phục",
        "",
        "1. **Train/Serve Crop Skew**: Tập cũ chủ yếu là ảnh nửa thân có đầu (`0..0.6`) hoặc áo cận (`dp_goc`), trong khi production cắt `[0.20..0.85]` làm mất cổ áo/logo và giữ lại nhiều quần/chân.",
        "2. **Resolution & Source Shortcut**: Trong `train`, `Uniform` là ảnh nét HD (`dp_goc`), `Non_Uniform` là crop mờ (`campus_images`, `bosung_NU`).",
        "3. **Thiếu Hard Negatives & Áo sơ mi trắng trong Val**: `val/Uniform` cũ không có sơ mi trắng HUIT; model cũng nhầm người mặc áo đen đeo thẻ thành `Uniform`.",
        "4. **Giải pháp**: Chuẩn hóa crop `shirt_focused` (`0.14..0.60`, truncated `0.22..0.92`), quay thêm video đối xứng bối cảnh tại nhà, lọc/đồng bộ tập cũ và train 2 vòng có Hard Sample Mining.",
        "",
    ])

    out_md = reports_dir / "diagnose_report.md"
    out_md.write_text("\n".join(report), encoding="utf-8")
    print("\n".join(report))
    print(f"\nSaved report to: {out_md}")


if __name__ == "__main__":
    main()
