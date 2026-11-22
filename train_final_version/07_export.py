"""
Stage 6: Export verified checkpoint to Final_System/models/kd_student_ver3.pt
and verify loading via Final_System/ai/classifier.py.

By default, NEVER overwrites Final_System/ai/config.py or ver1.pt unless
--apply-config is explicitly passed after reviewing evaluation results.

Usage:
    py -3.12 train_final_version/07_export.py --ckpt train_final_version/runs/v2/kd_student_best.pt --meta train_final_version/reports/calibration_report.json
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import torch

from crop_utils import CLASS_NAMES, FINAL_SYSTEM_DIR, get_crop_preset

if str(FINAL_SYSTEM_DIR) not in sys.path:
    sys.path.insert(0, str(FINAL_SYSTEM_DIR))

from ai.classifier import Classifier  # noqa: E402


def verify_load_and_infer(model_path: Path) -> None:
    clf = Classifier(str(model_path), num_class=len(CLASS_NAMES), labels=list(CLASS_NAMES))
    dummy = np.zeros((224, 224, 3), dtype=np.uint8)
    pred = clf.classify(dummy)
    assert pred.label in CLASS_NAMES, f"Unexpected label {pred.label}"
    assert 0.0 <= pred.confidence <= 1.0, f"Invalid confidence {pred.confidence}"
    print(f"[OK] Verified Classifier load & dummy inference: {pred}")


def apply_to_ai_config(model_name: str, classify_conf: float, preset_name: str) -> None:
    cfg_path = FINAL_SYSTEM_DIR / "ai" / "config.py"
    text = cfg_path.read_text(encoding="utf-8")
    preset = get_crop_preset(preset_name)

    replacements = [
        (r'(CLASSIFY_UNIFORM_PATH\s*=\s*ROOT_DIR\s*/\s*"models"\s*/\s*)"[^"]+"', rf'\1"{model_name}"'),
        (r"(CLASSIFY_CONF\s*=\s*)[0-9.]+", rf"\g<1>{classify_conf:.2f}"),
        (r"(UNIFORM_CROP_TOP\s*=\s*)[0-9.]+", rf"\g<1>{preset.top:.2f}"),
        (r"(UNIFORM_CROP_BOTTOM\s*=\s*)[0-9.]+", rf"\g<1>{preset.bottom:.2f}"),
        (r"(UNIFORM_CROP_TOP_TRUNCATED\s*=\s*)[0-9.]+", rf"\g<1>{preset.top_truncated:.2f}"),
        (r"(UNIFORM_CROP_BOTTOM_TRUNCATED\s*=\s*)[0-9.]+", rf"\g<1>{preset.bottom_truncated:.2f}"),
    ]
    for pat, rep in replacements:
        text, n = re.subn(pat, rep, text, count=1)
        if n != 1:
            raise RuntimeError(f"Could not uniquely match pattern {pat} in {cfg_path}")

    cfg_path.write_text(text, encoding="utf-8")
    print(f"[UPDATED] {cfg_path} -> model={model_name}, CLASSIFY_CONF={classify_conf:.2f}, preset={preset_name}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Export verified uniform model to Final_System/models/.")
    parser.add_argument("--ckpt", type=Path, required=True)
    parser.add_argument("--meta", type=Path, default=None, help="Optional calibration_report.json")
    parser.add_argument("--out-name", default="kd_student_ver3.pt")
    parser.add_argument("--classify-conf", type=float, default=None, help="Optional override for CLASSIFY_CONF (>=0.50).")
    parser.add_argument("--apply-config", action="store_true", help="Also update Final_System/ai/config.py")
    args = parser.parse_args()

    if not args.ckpt.exists():
        raise SystemExit(f"Không tìm thấy checkpoint: {args.ckpt}")

    dest = FINAL_SYSTEM_DIR / "models" / args.out_name
    if dest.name == "kd_student_seed42_best_ver1.pt":
        raise SystemExit("Không cho phép ghi đè trực tiếp ver1.pt!")

    # Load and re-save clean CPU state_dict so weights_only=True always succeeds
    sd = torch.load(args.ckpt, map_location="cpu", weights_only=True)
    torch.save(sd, dest)
    print(f"Exported weights to: {dest}")

    verify_load_and_infer(dest)

    calib = {}
    if args.meta and args.meta.exists():
        calib = json.loads(args.meta.read_text(encoding="utf-8"))

    preset_name = calib.get("crop_preset", "shirt_focused")
    best_thr = (
        float(args.classify_conf)
        if args.classify_conf is not None
        else float(calib.get("candidate_best_metrics", {}).get("threshold", 0.60))
    )
    if not (0.50 <= best_thr <= 0.95):
        raise SystemExit(f"CLASSIFY_CONF phải nằm trong [0.50, 0.95], nhận được: {best_thr}")

    meta_out = {
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "source_ckpt": str(args.ckpt),
        "arch": "mobilenetv3_large_100",
        "num_classes": 2,
        "class_names": list(CLASS_NAMES),
        "img_size": 224,
        "crop_preset": preset_name,
        "recommended_classify_conf": best_thr,
        "calibration_summary": calib,
    }
    meta_dest = dest.with_suffix(".meta.json")
    meta_dest.write_text(json.dumps(meta_out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved metadata to: {meta_dest}")

    if args.apply_config:
        apply_to_ai_config(args.out_name, best_thr, preset_name)
    else:
        print("\n[SAFE MODE] Chưa sửa Final_System/ai/config.py. Khi sẵn sàng kích hoạt hãy chạy lại với `--apply-config`.")


if __name__ == "__main__":
    main()
