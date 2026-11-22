"""
Stage 1: Extract uniform crops from newly filmed videos (and optionally video_sample/)
using the exact production detector + distance filter + brightness normalizer + crop preset.

Never touches Final_System/evaluation/videos/ (kept strictly held-out for field testing).

Expected input layout:
    train_final_version/videos_raw/Uniform/*.mp4
    train_final_version/videos_raw/Non_Uniform/*.mp4

Outputs:
    train_final_version/data/extracted_new/{Uniform,Non_Uniform}/*.jpg
    train_final_version/data/extracted_manifest.csv

Usage:
    py -3.12 train_final_version/01_extract_crops.py --smoke
    py -3.12 train_final_version/01_extract_crops.py --include-video-sample
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import cv2
import numpy as np

from crop_utils import (
    CLASS_NAMES,
    FINAL_SYSTEM_DIR,
    TRAIN_FINAL_DIR,
    VIDEO_EXTS,
    compute_dhash,
    crop_uniform_with_preset,
    dhash_hex,
    get_crop_preset,
    hamming_dist,
    image_stats_bgr,
    imwrite_unicode,
    infer_occlusion_tag,
    resize_max_dim,
)

if str(FINAL_SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(FINAL_SYSTEM_DIR))

import ai.config as my_config  # noqa: E402
from ai.brightness import BrightnessNormalizer  # noqa: E402
from ai.detector import Detector  # noqa: E402
from ai.my_utils import Utils  # noqa: E402

MANIFEST_FIELDS = [
    "crop_path",
    "label",
    "source_group",
    "clip_group",
    "occlusion_tag",
    "video_path",
    "track_id",
    "frame_idx",
    "timestamp_s",
    "width",
    "height",
    "wh_ratio",
    "luma_mean",
    "is_truncated",
    "dhash",
    "crop_preset",
    "brightness_norm",
]


def extract_from_video(
    video_path: Path,
    label: str,
    source_group: str,
    detector: Detector,
    preset_name: str,
    out_dir: Path,
    sample_interval_s: float = 0.35,
    min_dhash_dist: int = 5,
    min_crop_size: int = 44,
    max_crops_per_track: int = 45,
    use_brightness: bool = True,
    max_frames: int | None = None,
) -> list[dict]:
    preset = get_crop_preset(preset_name)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"[WARN] Cannot open video: {video_path}")
        return []

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    if not (1.0 <= fps <= 120.0):
        fps = 25.0
    # Run tracker every 2 frames to maintain ByteTrack stability; sample every N tracked steps
    tracked_stride = max(1, int(round((fps * sample_interval_s) / 2.0)))

    detector.reset_tracker()
    brightness = BrightnessNormalizer()
    last_hash_by_track: dict[int, int] = {}
    saved_by_track: dict[int, int] = {}
    rows: list[dict] = []

    clip_group = f"{source_group}__{video_path.stem}"
    occlusion_tag = infer_occlusion_tag(video_path)
    frame_idx = -1
    tracked_step = -1

    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            frame_idx += 1
            if max_frames is not None and frame_idx >= max_frames:
                break

            if frame_idx % 2 != 0:
                continue

            frame = resize_max_dim(frame, getattr(my_config, "MAX_VIDEO_FRAME_DIM", 1280))
            ai_frame = brightness.apply(frame) if use_brightness else frame
            tracks = detector.track(ai_frame)
            tracked_step += 1
            if tracked_step % tracked_stride != 0:
                continue

            img_h = ai_frame.shape[0]
            for tr in tracks:
                if saved_by_track.get(tr.track_id, 0) >= max_crops_per_track:
                    continue
                if not Utils.is_person_in_distance_range(ai_frame.shape, tr.bbox):
                    continue

                crop = crop_uniform_with_preset(ai_frame, tr.bbox, preset)
                if crop.size == 0:
                    continue
                ch, cw = crop.shape[:2]
                if cw < min_crop_size or ch < min_crop_size:
                    continue

                dh = compute_dhash(crop)
                prev_dh = last_hash_by_track.get(tr.track_id)
                if prev_dh is not None and hamming_dist(dh, prev_dh) < min_dhash_dist:
                    continue

                last_hash_by_track[tr.track_id] = dh
                saved_by_track[tr.track_id] = saved_by_track.get(tr.track_id, 0) + 1

                is_trunc = int(tr.bbox[3] >= img_h * (1.0 - preset.truncated_edge_ratio))
                fname = f"{clip_group}__t{tr.track_id}_f{frame_idx:05d}.jpg"
                dest = out_dir / label / fname
                if not imwrite_unicode(dest, crop, quality=92):
                    continue

                stats = image_stats_bgr(crop)
                rows.append({
                    "crop_path": str(dest.relative_to(TRAIN_FINAL_DIR)).replace("\\", "/"),
                    "label": label,
                    "source_group": source_group,
                    "clip_group": clip_group,
                    "occlusion_tag": occlusion_tag,
                    "video_path": str(video_path),
                    "track_id": tr.track_id,
                    "frame_idx": frame_idx,
                    "timestamp_s": round(frame_idx / fps, 2),
                    **stats,
                    "is_truncated": is_trunc,
                    "dhash": dhash_hex(dh),
                    "crop_preset": preset_name,
                    "brightness_norm": int(use_brightness),
                })
    finally:
        cap.release()

    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract uniform training crops from videos.")
    parser.add_argument("--videos-dir", type=Path, default=TRAIN_FINAL_DIR / "videos_raw")
    parser.add_argument("--out-dir", type=Path, default=TRAIN_FINAL_DIR / "data" / "extracted_new")
    parser.add_argument("--crop-preset", default="shirt_focused", choices=("shirt_focused", "prod_legacy"))
    parser.add_argument("--sample-interval", type=float, default=0.35, help="Seconds between sampled frames.")
    parser.add_argument("--min-dhash-dist", type=int, default=5, help="Skip near-identical track frames.")
    parser.add_argument("--max-per-track", type=int, default=45, help="Cap crops per person track.")
    parser.add_argument("--brightness", type=int, default=1, choices=(0, 1))
    parser.add_argument("--include-video-sample", action="store_true", help="Also extract Final_System/video_sample as unlabeled for review.")
    parser.add_argument("--smoke", action="store_true", help="Process only 1 video, max 40 frames.")
    args = parser.parse_args()

    args.videos_dir.mkdir(parents=True, exist_ok=True)
    for cls in CLASS_NAMES:
        (args.videos_dir / cls).mkdir(parents=True, exist_ok=True)

    jobs: list[tuple[Path, str, str]] = []
    for cls in CLASS_NAMES:
        for vp in sorted((args.videos_dir / cls).rglob("*")):
            if vp.is_file() and vp.suffix.lower() in VIDEO_EXTS:
                jobs.append((vp, cls, f"home_{cls.lower()}"))

    if args.include_video_sample:
        vs_dir = FINAL_SYSTEM_DIR / "video_sample"
        for vp in sorted(vs_dir.glob("*")):
            if vp.is_file() and vp.suffix.lower() in VIDEO_EXTS:
                jobs.append((vp, "Unlabeled_VideoSample", "video_sample"))

    if not jobs:
        print(f"Chưa có video nào trong `{args.videos_dir}/{{Uniform,Non_Uniform}}`.")
        print("Hãy quay video theo `train_final_version/FILMING_GUIDE.md` hoặc thêm `--include-video-sample`.")
        return

    if args.smoke:
        jobs = jobs[:1]

    detector = Detector(
        model_path=my_config.DETECT_PERSON_PATH,
        device=my_config.DEVICE,
        conf=my_config.DETECT_CONF,
        iou=my_config.IOU_THRESHOLD,
    )

    all_rows: list[dict] = []
    for vp, label, src_grp in jobs:
        occ_tag = infer_occlusion_tag(vp)
        print(f"Extracting [{label} | {occ_tag}] {vp.name} ...", flush=True)
        rows = extract_from_video(
            video_path=vp,
            label=label,
            source_group=src_grp,
            detector=detector,
            preset_name=args.crop_preset,
            out_dir=args.out_dir,
            sample_interval_s=args.sample_interval,
            min_dhash_dist=args.min_dhash_dist,
            max_crops_per_track=args.max_per_track,
            use_brightness=bool(args.brightness),
            max_frames=160 if args.smoke else None,
        )
        print(f"  -> saved {len(rows)} crops")
        all_rows.extend(rows)

    manifest_path = args.out_dir.parent / "extracted_manifest.csv"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with open(manifest_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"\nTổng số crop trích xuất: {len(all_rows)} | Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
