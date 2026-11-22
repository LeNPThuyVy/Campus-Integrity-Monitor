"""
Shared crop, preprocessing, and perceptual-hash utilities for train_final_version/.

Mirrors the exact runtime preprocessing path in Final_System/desktop/camera.py,
Final_System/ai/brightness.py, and Final_System/ai/my_utils.py so training crops
match live inference without train-serve skew.
"""
from __future__ import annotations

import os
import shutil
import stat
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
FINAL_SYSTEM_DIR = REPO_ROOT / "Final_System"
TRAIN_FINAL_DIR = Path(__file__).resolve().parent

if str(FINAL_SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(FINAL_SYSTEM_DIR))

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
VIDEO_EXTS = {".mp4", ".avi", ".mov", ".mkv", ".m4v", ".wmv"}
CLASS_NAMES = ("Non_Uniform", "Uniform")


@dataclass(frozen=True)
class CropPreset:
    name: str
    top: float
    bottom: float
    top_truncated: float
    bottom_truncated: float
    truncated_edge_ratio: float = 0.02


CROP_PRESETS: dict[str, CropPreset] = {
    # Shirt-focused crop: starts right below chin/jawline (keeps collar + chest logo + sleeves)
    # and stops near the hip/shirt hem (removes pants/legs noise while keeping head excluded).
    "shirt_focused": CropPreset(
        name="shirt_focused",
        top=0.14,
        bottom=0.60,
        top_truncated=0.22,
        bottom_truncated=0.92,
        truncated_edge_ratio=0.02,
    ),
    # Exact current Final_System/ai/config.py crop values (kept for A/B comparison).
    "prod_legacy": CropPreset(
        name="prod_legacy",
        top=0.20,
        bottom=0.85,
        top_truncated=0.30,
        bottom_truncated=1.00,
        truncated_edge_ratio=0.02,
    ),
}


def get_crop_preset(name: str = "shirt_focused") -> CropPreset:
    if name not in CROP_PRESETS:
        raise ValueError(f"Unknown crop preset {name!r}; expected one of {sorted(CROP_PRESETS)}")
    return CROP_PRESETS[name]


def resize_max_dim(frame: np.ndarray, max_dim: int = 1280) -> np.ndarray:
    """Match Final_System/desktop/camera.py video frame downscaling."""
    if max_dim <= 0:
        return frame
    h, w = frame.shape[:2]
    longest = max(h, w)
    if longest <= max_dim:
        return frame
    scale = max_dim / longest
    new_w = max(1, int(round(w * scale)))
    new_h = max(1, int(round(h * scale)))
    return cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LINEAR)


def crop_uniform_with_preset(frame: np.ndarray, bbox: list[float], preset: CropPreset) -> np.ndarray:
    """Apply the exact Utils.crop_uniform_region logic using the given CropPreset."""
    image_h, image_w = frame.shape[:2]
    x1, y1, x2, y2 = map(int, bbox[:4])
    is_truncated = y2 >= image_h * (1.0 - preset.truncated_edge_ratio)

    x1 = max(0, x1)
    y1 = max(0, y1)
    x2 = min(image_w, x2)
    y2 = min(image_h, y2)

    person_h = y2 - y1
    if person_h <= 0 or x2 - x1 <= 0:
        return np.empty((0, 0, 3), dtype=frame.dtype)

    if is_truncated:
        top, bottom = preset.top_truncated, preset.bottom_truncated
    else:
        top, bottom = preset.top, preset.bottom

    crop_y1 = y1 + int(person_h * top)
    crop_y2 = max(crop_y1 + 1, min(y2, y1 + int(person_h * bottom)))
    return frame[crop_y1:crop_y2, x1:x2]


def imread_unicode(path: str | Path) -> np.ndarray | None:
    """Safely read BGR image on Windows paths containing Unicode."""
    data = np.fromfile(str(path), dtype=np.uint8)
    if data.size == 0:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def imwrite_unicode(path: str | Path, bgr: np.ndarray, quality: int = 92) -> bool:
    """Safely write BGR image on Windows paths containing Unicode."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ext = path.suffix.lower() or ".jpg"
    params = [cv2.IMWRITE_JPEG_QUALITY, quality] if ext in {".jpg", ".jpeg"} else []
    ok, buf = cv2.imencode(ext, bgr, params)
    if not ok:
        return False
    buf.tofile(str(path))
    return True


def compute_dhash(img_or_path: np.ndarray | Image.Image | str | Path, hash_size: int = 8) -> int:
    """Compute a 64-bit difference hash (dHash) for near-duplicate deduplication."""
    if isinstance(img_or_path, (str, Path)):
        with Image.open(img_or_path) as im:
            gray = im.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.BILINEAR)
            arr = np.asarray(gray, dtype=np.int16)
    elif isinstance(img_or_path, Image.Image):
        gray = img_or_path.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.BILINEAR)
        arr = np.asarray(gray, dtype=np.int16)
    else:
        # BGR numpy array
        gray = cv2.cvtColor(img_or_path, cv2.COLOR_BGR2GRAY)
        resized = cv2.resize(gray, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
        arr = resized.astype(np.int16)

    diff = arr[:, 1:] > arr[:, :-1]  # [hash_size, hash_size]
    bits = diff.flatten()
    h = 0
    for b in bits:
        h = (h << 1) | int(b)
    return h


def dhash_hex(h: int) -> str:
    return f"{h:016x}"


def infer_occlusion_tag(path: str | Path) -> str:
    """Infer occlusion scenario tag from video/crop filename or parent folder name.

    Conventions:
        occ_jacket*   -> 'occ_jacket'
        occ_backpack* / occ_balo* / occ_bag* -> 'occ_backpack'
        occ_carry* / occ_book* / occ_arm*    -> 'occ_carry'
        occ_* or parent folder 'occluded'/'occ_*' -> 'occ_other'
        anything else -> 'clean'
    """
    p = Path(path)
    parts = [p.stem.lower(), *(parent.name.lower() for parent in list(p.parents)[:2])]
    joined = " ".join(parts)
    if "occ_jacket" in joined or "occ_aokhoac" in joined:
        return "occ_jacket"
    if any(k in joined for k in ("occ_backpack", "occ_balo", "occ_bag", "occ_strap")):
        return "occ_backpack"
    if any(k in joined for k in ("occ_carry", "occ_book", "occ_arm", "occ_hand")):
        return "occ_carry"
    if any(part.startswith("occ_") or part == "occluded" for part in parts):
        return "occ_other"
    return "clean"


def is_occluded_tag(tag: str | None) -> bool:
    return bool(tag and str(tag).strip().lower() not in ("", "clean", "none"))


def hamming_dist(h1: int, h2: int) -> int:
    return (h1 ^ h2).bit_count()


def safe_rmtree(path: Path, retries: int = 5) -> None:
    """Remove directory contents safely on Windows/OneDrive without crashing on transient folder locks."""
    path = Path(path)
    if not path.exists():
        return
    # Remove files first so even if OneDrive temporarily locks an empty folder, no stale data remains
    for p in sorted(path.rglob("*"), reverse=True):
        if p.is_file() or p.is_symlink():
            for attempt in range(retries):
                try:
                    os.chmod(p, stat.S_IWRITE)
                    p.unlink(missing_ok=True)
                    break
                except PermissionError:
                    if attempt == retries - 1:
                        raise
                    time.sleep(0.12)
        elif p.is_dir():
            for attempt in range(retries):
                try:
                    p.rmdir()
                    break
                except OSError:
                    if attempt < retries - 1:
                        time.sleep(0.12)
    try:
        shutil.rmtree(path, ignore_errors=True)
    except Exception:
        pass


def image_stats_bgr(bgr: np.ndarray) -> dict[str, float]:
    """Return width, height, aspect ratio (w/h), and mean LAB L-channel brightness."""
    h, w = bgr.shape[:2]
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_mean = float(lab[:, :, 0].mean())
    return {
        "width": int(w),
        "height": int(h),
        "wh_ratio": round(w / max(1, h), 3),
        "luma_mean": round(l_mean, 2),
    }
