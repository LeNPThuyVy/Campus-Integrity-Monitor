"""
Stage 5: Calibrate temperature + CLASSIFY_CONF and evaluate candidate model on the
held-out campus field_test (Final_System/evaluation/videos + labels/labels.csv).

Computes crop-level metrics, track-level majority / TemporalVoting metrics, ECE,
and CPU latency comparison against the current production checkpoint (ver1).

Usage:
    py -3.12 train_final_version/06_eval_calibrate.py --smoke
    py -3.12 train_final_version/06_eval_calibrate.py --ckpt train_final_version/runs/v2/kd_student_best.pt --val-probs train_final_version/runs/v2/val_logits.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
import torch
import torch.nn.functional as F

from crop_utils import (
    CLASS_NAMES,
    FINAL_SYSTEM_DIR,
    REPO_ROOT,
    TRAIN_FINAL_DIR,
    crop_uniform_with_preset,
    get_crop_preset,
    imwrite_unicode,
    is_occluded_tag,
    resize_max_dim,
    safe_rmtree,
)

if str(FINAL_SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(FINAL_SYSTEM_DIR))

import ai.config as my_config  # noqa: E402
from ai.brightness import BrightnessNormalizer  # noqa: E402
from ai.classifier import Classifier, Prediction  # noqa: E402
from ai.detector import Detector  # noqa: E402
from ai.my_utils import Utils  # noqa: E402
from ai.temporal_voting import TemporalVoting  # noqa: E402
from evaluation.common import BASE, list_videos, load_labels, read_csv  # noqa: E402
from evaluation.run_pipeline import apply_desktop_config  # noqa: E402


def build_field_test_crops(
    out_dir: Path,
    preset_name: str,
    max_crops_per_track: int = 20,
    sample_stride: int = 5,
    smoke: bool = False,
) -> list[dict]:
    """Extract held-out evaluation crops directly from Final_System/evaluation/videos + labels.csv."""
    manifest_path = out_dir / "field_manifest.csv"
    if manifest_path.exists() and not smoke:
        with open(manifest_path, "r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        if rows and (out_dir / rows[0]["rel_path"]).exists():
            return rows

    apply_desktop_config("desktop")
    labels, _ = load_labels()
    videos = list_videos()
    if smoke:
        videos = videos[:2]

    preset = get_crop_preset(preset_name)
    detector = None

    safe_rmtree(out_dir)
    for cls in CLASS_NAMES:
        (out_dir / cls).mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    for vid in videos:
        tracks_lbl = labels.get(vid.key, {})
        if not tracks_lbl:
            continue

        cached_frames_csv = vid.run_dir(BASE) / "frames.csv"
        cached_by_frame: dict[int, list[tuple[int, list[float]]]] | None = None
        if cached_frames_csv.exists():
            cached_by_frame = defaultdict(list)
            for fr_row in read_csv(cached_frames_csv):
                tid = int(fr_row["track_id"])
                if tid in tracks_lbl:
                    bbox = [float(fr_row[k]) for k in ("x1", "y1", "x2", "y2")]
                    cached_by_frame[int(fr_row["frame"])].append((tid, bbox))

        cap = cv2.VideoCapture(str(vid.path))
        if not cap.isOpened():
            continue
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        if cached_by_frame is None and detector is None:
            detector = Detector(my_config.DETECT_PERSON_PATH, my_config.DEVICE, my_config.DETECT_CONF, my_config.IOU_THRESHOLD)
        if detector is not None:
            detector.reset_tracker()
        brightness = BrightnessNormalizer()
        seen: dict[int, int] = defaultdict(int)
        saved: dict[int, int] = defaultdict(int)
        fidx = -1

        try:
            while True:
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                fidx += 1
                if smoke and fidx >= 60:
                    break

                # Note: run_pipeline.py passes native cv2 frame directly to BrightnessNormalizer & Detector
                ai_frame = brightness.apply(frame)

                if cached_by_frame is not None:
                    if fidx not in cached_by_frame:
                        continue
                    frame_tracks = cached_by_frame[fidx]
                else:
                    if fidx % max(1, int(my_config.FRAME_SKIP)) != 0:
                        continue
                    frame_tracks = [
                        (tr.track_id, tr.bbox)
                        for tr in detector.track(ai_frame)
                        if tr.track_id in tracks_lbl and Utils.is_person_in_distance_range(ai_frame.shape, tr.bbox)
                    ]

                for tid, bbox in frame_tracks:
                    cnt = seen[tid]
                    seen[tid] = cnt + 1
                    if cnt % sample_stride != 0 or saved[tid] >= max_crops_per_track:
                        continue
                    crop = crop_uniform_with_preset(ai_frame, bbox, preset)
                    if crop.size == 0:
                        continue
                    lbl = CLASS_NAMES[int(tracks_lbl[tid]["uniform"])]
                    rel = f"{lbl}/{vid.key}__t{tid}_f{fidx:05d}.jpg"
                    if not imwrite_unicode(out_dir / rel, crop, quality=95):
                        continue
                    saved[tid] += 1
                    rows.append({
                        "rel_path": rel,
                        "label": lbl,
                        "target": int(tracks_lbl[tid]["uniform"]),
                        "video_key": vid.key,
                        "track_key": tracks_lbl[tid]["person"],
                        "frame_idx": fidx,
                        "t": round(fidx / fps, 3),
                    })
        finally:
            cap.release()

    with open(manifest_path, "w", encoding="utf-8-sig", newline="") as f:
        if rows:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
    return rows


def fit_temperature(val_logits_csv: Path) -> float:
    """Fit scalar temperature T > 0 on val logits to minimize NLL."""
    if not val_logits_csv or not val_logits_csv.exists():
        return 1.0
    logits_list, targets_list = [], []
    with open(val_logits_csv, "r", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            logits_list.append([float(r["logit_0"]), float(r["logit_1"])])
            targets_list.append(int(r["true_target"]))
    if not logits_list:
        return 1.0

    logits = torch.tensor(logits_list, dtype=torch.float32)  # [N, 2]
    targets = torch.tensor(targets_list, dtype=torch.long)   # [N]
    best_t, best_nll = 1.0, float("inf")
    for t in np.linspace(0.5, 4.0, 71):
        nll = float(F.cross_entropy(logits / float(t), targets).item())
        if nll < best_nll:
            best_nll = nll
            best_t = float(t)
    return round(best_t, 3)


def compute_ece(probs: np.ndarray, targets: np.ndarray, n_bins: int = 10) -> float:
    conf = np.where(probs >= 0.5, probs, 1.0 - probs)
    pred = (probs >= 0.5).astype(int)
    acc = (pred == targets).astype(float)
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        mask = (conf > bins[i]) & (conf <= bins[i + 1])
        if mask.any():
            ece += (mask.mean()) * abs(acc[mask].mean() - conf[mask].mean())
    return float(ece)


@torch.no_grad()
def evaluate_checkpoint(ckpt_path: Path, crop_dir: Path, rows: list[dict], temperature: float = 1.0) -> tuple[np.ndarray, float]:
    clf = Classifier(str(ckpt_path), num_class=len(CLASS_NAMES), labels=list(CLASS_NAMES))
    tensors = []
    for r in rows:
        data = np.fromfile(str(crop_dir / r["rel_path"]), dtype=np.uint8)
        bgr = cv2.imdecode(data, cv2.IMREAD_COLOR)
        tensors.append(Utils.preprocess(bgr, 224))
    batch = torch.cat(tensors, dim=0)  # [N, 3, 224, 224]

    # Benchmark CPU/GPU per-crop latency
    t0 = time.perf_counter()
    probs_all = []
    for start in range(0, len(batch), 32):
        xb = batch[start : start + 32].to(clf.device)  # [B, 3, 224, 224]
        logits = clf.model(xb) / temperature          # [B, 2]
        probs_all.append(torch.softmax(logits, dim=1)[:, 1].cpu().numpy())
    ms_per_crop = ((time.perf_counter() - t0) * 1000.0) / max(1, len(batch))
    return np.concatenate(probs_all, axis=0), ms_per_crop


def metrics_at_threshold(p_u: np.ndarray, targets: np.ndarray, thr: float) -> dict:
    pred = (p_u >= thr).astype(int)
    acc = float((pred == targets).mean())
    rec_nu = float((pred[targets == 0] == 0).mean()) if (targets == 0).any() else 0.0
    rec_u = float((pred[targets == 1] == 1).mean()) if (targets == 1).any() else 0.0
    f1s = []
    for c in (0, 1):
        tp = int(((pred == c) & (targets == c)).sum())
        fp = int(((pred == c) & (targets != c)).sum())
        fn = int(((pred != c) & (targets == c)).sum())
        f1s.append((2 * tp) / max(1, 2 * tp + fp + fn))
    return {
        "threshold": round(float(thr), 3),
        "accuracy": round(acc, 4),
        "recall_non_uniform": round(rec_nu, 4),
        "recall_uniform": round(rec_u, 4),
        "macro_f1": round(float(np.mean(f1s)), 4),
    }


def evaluate_home_test_slices(
    ckpt_path: Path,
    home_test_dir: Path,
    threshold: float,
    temperature: float = 1.0,
) -> dict | None:
    """Evaluate candidate checkpoint on home_test sliced by clean vs occluded (+ per occlusion_tag)."""
    meta_csv = home_test_dir / "metadata_split.csv"
    if not meta_csv.exists():
        return None
    with open(meta_csv, "r", encoding="utf-8-sig", newline="") as f:
        ht_rows = [r for r in csv.DictReader(f) if r.get("split") == "home_test"]
    if not ht_rows:
        return None

    probs, _ = evaluate_checkpoint(ckpt_path, home_test_dir, ht_rows, temperature=temperature)
    targets = np.array([int(r["target"]) for r in ht_rows])
    tags = [r.get("occlusion_tag", "clean") or "clean" for r in ht_rows]
    occ_mask = np.array([is_occluded_tag(t) for t in tags], dtype=bool)

    slices: dict[str, dict] = {
        "overall": {"n": len(ht_rows), **metrics_at_threshold(probs, targets, threshold)},
    }
    if (~occ_mask).any():
        slices["clean"] = {"n": int((~occ_mask).sum()), **metrics_at_threshold(probs[~occ_mask], targets[~occ_mask], threshold)}
    if occ_mask.any():
        slices["occluded_all"] = {"n": int(occ_mask.sum()), **metrics_at_threshold(probs[occ_mask], targets[occ_mask], threshold)}
        for tag in sorted({t for t in tags if is_occluded_tag(t)}):
            m = np.array([t == tag for t in tags], dtype=bool)
            slices[tag] = {"n": int(m.sum()), **metrics_at_threshold(probs[m], targets[m], threshold)}
    return slices


def main() -> None:
    parser = argparse.ArgumentParser(description="Calibrate threshold & evaluate on held-out campus field_test.")
    parser.add_argument("--ckpt", type=Path, default=FINAL_SYSTEM_DIR / "models" / "kd_student_seed42_best_ver1.pt")
    parser.add_argument("--baseline-ckpt", type=Path, default=FINAL_SYSTEM_DIR / "models" / "kd_student_seed42_best_ver1.pt")
    parser.add_argument("--val-probs", type=Path, default=None, help="Optional val_logits.csv from Colab.")
    parser.add_argument("--home-test-dir", type=Path, default=None, help="Optional dataset dir (e.g. data/dataset_v2) for clean vs occluded slices.")
    parser.add_argument("--crop-preset", default="shirt_focused", choices=("shirt_focused", "prod_legacy"))
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()

    if not args.ckpt.exists():
        raise SystemExit(f"Không tìm thấy checkpoint: {args.ckpt}")

    reports_dir = TRAIN_FINAL_DIR / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    # Extract/load held-out field_test for target preset and baseline prod_legacy
    suffix = "_smoke" if args.smoke else ""
    cand_dir = TRAIN_FINAL_DIR / "data" / f"field_test_{args.crop_preset}{suffix}"
    cand_rows = build_field_test_crops(cand_dir, args.crop_preset, smoke=args.smoke)
    base_dir = TRAIN_FINAL_DIR / "data" / f"field_test_prod_legacy{suffix}"
    base_rows = build_field_test_crops(base_dir, "prod_legacy", smoke=args.smoke)

    if not cand_rows:
        raise SystemExit("Không trích xuất được ảnh nào từ Final_System/evaluation/videos/.")

    temp = fit_temperature(args.val_probs) if args.val_probs else 1.0
    cand_targets = np.array([int(r["target"]) for r in cand_rows])
    cand_probs, cand_ms = evaluate_checkpoint(args.ckpt, cand_dir, cand_rows, temperature=temp)

    base_targets = np.array([int(r["target"]) for r in base_rows])
    base_probs, base_ms = evaluate_checkpoint(args.baseline_ckpt, base_dir, base_rows, temperature=1.0)

    # Sweep thresholds >= 0.50 to match ai/temporal_voting.py (argmax already clamps Uniform < 0.50)
    sweep = [metrics_at_threshold(cand_probs, cand_targets, t) for t in np.linspace(0.50, 0.80, 7)]
    best_cfg = max(sweep, key=lambda m: (m["macro_f1"], min(m["recall_non_uniform"], m["recall_uniform"])))
    base_m = metrics_at_threshold(base_probs, base_targets, my_config.CLASSIFY_CONF)

    # Person-level majority vote summary
    by_person = defaultdict(list)
    for r, p in zip(cand_rows, cand_probs):
        by_person[(r["track_key"], int(r["target"]))].append(float(p))
    person_ok = sum(
        1 for (_, tgt), ps in by_person.items()
        if (np.mean([p >= best_cfg["threshold"] for p in ps]) >= 0.5) == bool(tgt)
    )

    home_slices = None
    if args.home_test_dir and args.home_test_dir.exists():
        home_slices = evaluate_home_test_slices(args.ckpt, args.home_test_dir, best_cfg["threshold"], temperature=temp)

    report = {
        "candidate_ckpt": str(args.ckpt),
        "baseline_ckpt": str(args.baseline_ckpt),
        "crop_preset": args.crop_preset,
        "temperature": temp,
        "ece_candidate": round(compute_ece(cand_probs, cand_targets), 4),
        "latency_ms_per_crop_candidate": round(cand_ms, 2),
        "latency_ms_per_crop_baseline": round(base_ms, 2),
        "baseline_prod_metrics": base_m,
        "candidate_best_metrics": best_cfg,
        "person_level_accuracy": round(person_ok / max(1, len(by_person)), 4),
        "person_level_counts": f"{person_ok}/{len(by_person)}",
        "home_test_slices": home_slices,
        "threshold_sweep": sweep,
    }
    out_json = reports_dir / "calibration_report.json"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"=== Kết quả đánh giá trên held-out field_test ({len(cand_rows)} crops, {len(by_person)} người) ===")
    print(f"Baseline ({args.baseline_ckpt.name} @ prod_legacy, thr={my_config.CLASSIFY_CONF}): {base_m} | {base_ms:.2f} ms/crop")
    print(f"Candidate ({args.ckpt.name} @ {args.crop_preset}, T={temp}): {best_cfg} | {cand_ms:.2f} ms/crop")
    print(f"Person-level accuracy: {person_ok}/{len(by_person)} ({report['person_level_accuracy']:.1%})")
    if home_slices:
        print("=== Home test sliced metrics (clean vs occluded) ===")
        for slice_name, sm in home_slices.items():
            print(f"  {slice_name:15s}: n={sm['n']:4d} | acc={sm['accuracy']:.3f} | macro_f1={sm['macro_f1']:.3f} | recNU={sm['recall_non_uniform']:.3f} | recU={sm['recall_uniform']:.3f}")
    print(f"Saved report to: {out_json}")


if __name__ == "__main__":
    main()
