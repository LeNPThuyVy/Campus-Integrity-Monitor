"""
Turn voted per-track results into violation events with an evidence crop.

Rules
- A track produces an event only when BOTH criteria have a final (non-Waiting) label and at
  least one of them is a violation. Combined states map to the violation codes used by the API:
    Non_Uniform + Card    -> UNIFORM   (sai đồng phục)
    Uniform     + No_Card -> NO_CARD   (thiếu thẻ)
    Non_Uniform + No_Card -> BOTH      (vi phạm cả hai)
    Uniform     + Card    -> no event  (đúng tác phong)
- Anti-repeat: a track is reported at most once per EVENT_DEDUP_SECONDS, so one person walking
  past the camera does not create a stream of records.
- Minimum observation: no event before a track has been visible EVENT_MIN_TRACK_SECONDS, so the
  violation type is not locked in from the first few frames.
- Stable status: the combined status must stay the same for EVENT_STABLE_SECONDS and each
  criterion must have at least EVENT_MIN_VOTES samples before the event is sent. An early, still
  noisy decision (e.g. UNIFORM while the card vote is about to become No_Card -> BOTH) would
  otherwise be the only record the API ever receives for that person, because of the anti-repeat
  window. The evidence crop is taken on the frame where the status is confirmed.
- The evidence crop must be a valid, non-trivial image; otherwise no event is created for now
  (the track can still be reported on a later frame).
- No identity: events only contain time, camera, type, confidences and the crop.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime

import cv2
import numpy as np

import ai.config as my_config

COMPLIANT = "COMPLIANT"
VIOLATION_LABELS = {
    "UNIFORM": "Sai đồng phục",
    "NO_CARD": "Thiếu thẻ sinh viên",
    "BOTH": "Sai đồng phục và thiếu thẻ",
}


def combined_status(uniform_label: str, card_label: str) -> str | None:
    """Return UNIFORM / NO_CARD / BOTH / COMPLIANT, or None while still Waiting."""
    if uniform_label == "Waiting" or card_label == "Waiting":
        return None
    wrong_uniform = uniform_label == "Non_Uniform"
    no_card = card_label == "No_Card"
    if wrong_uniform and no_card:
        return "BOTH"
    if wrong_uniform:
        return "UNIFORM"
    if no_card:
        return "NO_CARD"
    return COMPLIANT


def crop_evidence(frame: np.ndarray, bbox, padding: float | None = None, min_size: int | None = None):
    """Crop the whole person box (with a small margin). Returns None when the crop is not usable."""
    if frame is None or not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.size == 0:
        return None
    padding = my_config.EVIDENCE_PADDING if padding is None else padding
    min_size = my_config.EVIDENCE_MIN_SIZE if min_size is None else min_size
    image_h, image_w = frame.shape[:2]
    try:
        x1, y1, x2, y2 = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return None
    if not all(np.isfinite([x1, y1, x2, y2])) or x2 <= x1 or y2 <= y1:
        return None
    pad_x, pad_y = (x2 - x1) * padding, (y2 - y1) * padding
    left, top = max(0, int(x1 - pad_x)), max(0, int(y1 - pad_y))
    right, bottom = min(image_w, int(x2 + pad_x)), min(image_h, int(y2 + pad_y))
    if right - left < min_size or bottom - top < min_size:
        return None
    crop = frame[top:bottom, left:right].copy()
    # Reject frames with no information (e.g. a black frame from a disconnected camera).
    if float(crop.std()) < 2.0:
        return None
    return crop


def score_evidence_crop(frame: np.ndarray, bbox, crop: np.ndarray) -> float:
    """Score an evidence crop by framing (unclipped edges), ideal person size, and sharpness."""
    if frame is None or crop is None or not isinstance(crop, np.ndarray) or crop.size == 0:
        return -1.0
    frame_h, frame_w = frame.shape[:2]
    if frame_h <= 0 or frame_w <= 0:
        return -1.0
    try:
        x1, y1, x2, y2 = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return -1.0
    if not all(np.isfinite([x1, y1, x2, y2])) or x2 <= x1 or y2 <= y1:
        return -1.0

    # 1. Edge margin score: avoid crops clipped by the frame borders (especially walking off-screen).
    margin_x = max(2.0, frame_w * 0.02)
    margin_y = max(2.0, frame_h * 0.02)
    clipped = 0
    if x1 <= margin_x:
        clipped += 1
    if x2 >= frame_w - margin_x:
        clipped += 1
    if y1 <= margin_y:
        clipped += 1
    if y2 >= frame_h - margin_y:
        clipped += 1
    edge_score = 2.0 - 0.6 * clipped

    # 2. Ideal person height ratio (sweet spot 0.35..0.75 shows shirt & student card clearly).
    h_ratio = (y2 - y1) / frame_h
    if 0.35 <= h_ratio <= 0.75:
        size_score = 1.5
    elif h_ratio < 0.35:
        size_score = 1.5 * max(0.0, h_ratio / 0.35)
    else:
        size_score = 1.5 * max(0.2, 1.0 - (h_ratio - 0.75) / 0.35)

    # 3. Sharpness via Laplacian variance (penalizes motion blur, saturates on clean sharp frames).
    ch, cw = crop.shape[:2]
    max_side = max(ch, cw)
    sample = crop
    if max_side > 128:
        scale = 128.0 / max_side
        sample = cv2.resize(crop, (max(8, int(cw * scale)), max(8, int(ch * scale))), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(sample, cv2.COLOR_BGR2GRAY) if sample.ndim == 3 else sample
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    sharpness_score = min(lap_var / 120.0, 1.0)

    return edge_score + size_score + sharpness_score


def _compute_appearance_hist(frame: np.ndarray, bbox) -> np.ndarray | None:
    """Compute a normalized 2D HSV Hue-Saturation histogram on the person's torso/shirt region."""
    if frame is None or not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.size == 0:
        return None
    frame_h, frame_w = frame.shape[:2]
    try:
        x1, y1, x2, y2 = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return None
    if not all(np.isfinite([x1, y1, x2, y2])) or x2 <= x1 or y2 <= y1:
        return None

    bw = x2 - x1
    bh = y2 - y1
    tx1 = max(0, int(x1 + bw * 0.15))
    tx2 = min(frame_w, int(x2 - bw * 0.15))
    ty1 = max(0, int(y1 + bh * 0.15))
    ty2 = min(frame_h, int(y1 + bh * 0.65))
    if tx2 - tx1 < 8 or ty2 - ty1 < 8:
        return None

    torso = frame[ty1:ty2, tx1:tx2]
    hsv = cv2.cvtColor(torso, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    if float(hist.sum()) <= 0.0:
        return None
    cv2.normalize(hist, hist, alpha=1.0, beta=0.0, norm_type=cv2.NORM_L1)
    return hist.astype(np.float32)


def _bbox_iou(b1, b2) -> float:
    x1 = max(float(b1[0]), float(b2[0]))
    y1 = max(float(b1[1]), float(b2[1]))
    x2 = min(float(b1[2]), float(b2[2]))
    y2 = min(float(b1[3]), float(b2[3]))
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if inter <= 0.0:
        return 0.0
    area1 = max(0.0, float(b1[2]) - float(b1[0])) * max(0.0, float(b1[3]) - float(b1[1]))
    area2 = max(0.0, float(b2[2]) - float(b2[0])) * max(0.0, float(b2[3]) - float(b2[1]))
    union = area1 + area2 - inter
    return (inter / union) if union > 0.0 else 0.0


def _normalized_center_dist(b1, b2, frame_shape) -> float:
    frame_h, frame_w = frame_shape[:2]
    diag = math.hypot(frame_w, frame_h)
    if diag <= 0.0:
        return 1.0
    cx1 = (float(b1[0]) + float(b1[2])) * 0.5
    cy1 = (float(b1[1]) + float(b1[3])) * 0.5
    cx2 = (float(b2[0]) + float(b2[2])) * 0.5
    cy2 = (float(b2[1]) + float(b2[3])) * 0.5
    return math.hypot(cx2 - cx1, cy2 - cy1) / diag


@dataclass
class _CandidateState:
    status: str
    since: datetime
    stable_frames: int
    best_crop: np.ndarray | None = field(default=None, repr=False)
    best_score: float = -1.0


@dataclass
class _ReportedSignature:
    track_id: int
    violation_code: str
    bbox: list[float]
    last_seen: datetime
    hist: np.ndarray | None = field(default=None, repr=False)


@dataclass
class ViolationEvent:
    event_id: str
    track_id: int
    violation_code: str
    occurred_at: datetime  # timezone-aware
    uniform_confidence: float | None
    card_confidence: float | None
    crop: np.ndarray = field(repr=False)

    @property
    def label(self) -> str:
        return VIOLATION_LABELS[self.violation_code]


class ViolationEventDetector:
    def __init__(self, dedup_seconds: float | None = None, stable_seconds: float | None = None,
                 min_votes: int | None = None, stable_frames: int | None = None,
                 require_convergence: bool | None = None):
        self.dedup_seconds = my_config.EVENT_DEDUP_SECONDS if dedup_seconds is None else dedup_seconds
        # None -> read from config on every frame (so runtime/test config changes apply).
        self._stable_seconds = stable_seconds
        self._min_votes = min_votes
        self._stable_frames = stable_frames
        self._require_convergence = require_convergence
        self._reported: dict[int, datetime] = {}
        self._reported_signatures: dict[int, _ReportedSignature] = {}
        self._track_alias: dict[int, int] = {}
        self._first_seen: dict[int, datetime] = {}
        self._last_seen: dict[int, datetime] = {}
        self._candidate: dict[int, _CandidateState] = {}
        self.last_suppressed_aliases: list[tuple[int, str]] = []

    @property
    def stable_seconds(self) -> float:
        if self._stable_seconds is not None:
            return self._stable_seconds
        return getattr(my_config, "EVENT_STABLE_SECONDS", 0)

    @property
    def stable_frames(self) -> int:
        if self._stable_frames is not None:
            return max(1, int(self._stable_frames))
        if self.stable_seconds <= 0:
            return 1
        return max(1, int(getattr(my_config, "EVENT_STABLE_FRAMES", 4)))

    @property
    def require_convergence(self) -> bool:
        if self._require_convergence is not None:
            return bool(self._require_convergence)
        return self.stable_seconds > 0

    @property
    def min_votes(self) -> int:
        if self._min_votes is not None:
            return self._min_votes
        return getattr(my_config, "EVENT_MIN_VOTES", 0)

    def reset(self, keep_reported: bool = False):
        if not keep_reported:
            self._reported.clear()
            self._reported_signatures.clear()
            self._track_alias.clear()
        self._first_seen.clear()
        self._last_seen.clear()
        self._candidate.clear()
        self.last_suppressed_aliases.clear()

    def _reid_window(self) -> float:
        cfg_win = float(getattr(my_config, "EVENT_REID_WINDOW_SECONDS", 20))
        return min(float(self.dedup_seconds), max(0.0, cfg_win))

    def _match_reported_signature(
        self, frame: np.ndarray, bbox, now: datetime, hist: np.ndarray | None
    ) -> _ReportedSignature | None:
        reid_window = self._reid_window()
        if reid_window <= 0 or not self._reported_signatures:
            return None
        hist_thr = float(getattr(my_config, "EVENT_REID_HIST_THRESHOLD", 0.72))
        max_dist = float(getattr(my_config, "EVENT_REID_MAX_CENTER_DIST", 0.35))
        best_sig: _ReportedSignature | None = None
        best_sim = -1.0
        for sig in self._reported_signatures.values():
            if (now - sig.last_seen).total_seconds() > reid_window:
                continue
            spatial_match = (
                _bbox_iou(sig.bbox, bbox) >= 0.15
                or _normalized_center_dist(sig.bbox, bbox, frame.shape) <= max_dist
            )
            if not spatial_match:
                continue
            if hist is None or sig.hist is None:
                continue
            sim = float(cv2.compareHist(sig.hist, hist, cv2.HISTCMP_CORREL))
            if sim >= hist_thr and sim > best_sim:
                best_sim = sim
                best_sig = sig
        return best_sig

    def process(self, frame: np.ndarray, pipeline_results, voting_results: dict, now: datetime) -> list[ViolationEvent]:
        events: list[ViolationEvent] = []
        self.last_suppressed_aliases = []
        self._forget_old(now)
        min_track_seconds = getattr(my_config, "EVENT_MIN_TRACK_SECONDS", 0)
        stable_seconds = self.stable_seconds
        stable_frames = self.stable_frames
        require_conv = self.require_convergence
        min_votes = self.min_votes
        for result in pipeline_results:
            self._first_seen.setdefault(result.track_id, now)
            self._last_seen[result.track_id] = now
            if result.track_id in self._reported:
                self._reported[result.track_id] = now  # still visible: extend the dedup window
                orig_id = self._track_alias.get(result.track_id, result.track_id)
                sig = self._reported_signatures.get(orig_id)
                if sig is not None:
                    sig.bbox = [float(v) for v in result.bbox]
                    sig.last_seen = now
                continue
            vote = voting_results.get(result.track_id)
            if vote is None:
                continue
            status = combined_status(vote.uniform_label, vote.card_label)
            if status is None or status == COMPLIANT:
                self._candidate.pop(result.track_id, None)
                continue
            if require_conv and not getattr(vote, "is_converged", True):
                # Recent frames are reversing or unsettled; reset stability wait until converged.
                self._candidate.pop(result.track_id, None)
                continue

            crop = crop_evidence(frame, result.bbox)
            crop_score = score_evidence_crop(frame, result.bbox, crop) if crop is not None else -1.0
            cand = self._candidate.get(result.track_id)
            if cand is None or cand.status != status:
                # New or changed status: restart the stability timer and best-frame buffer.
                cand = _CandidateState(
                    status=status,
                    since=now,
                    stable_frames=1,
                    best_crop=crop,
                    best_score=crop_score,
                )
                self._candidate[result.track_id] = cand
            else:
                cand.stable_frames += 1
                if crop is not None and (cand.best_crop is None or crop_score >= cand.best_score):
                    cand.best_crop = crop
                    cand.best_score = crop_score

            if (getattr(vote, "uniform_votes", 0) < min_votes
                    or getattr(vote, "card_votes", 0) < min_votes):
                continue
            if (now - cand.since).total_seconds() < stable_seconds:
                continue
            if cand.stable_frames < stable_frames:
                continue
            if (now - self._first_seen[result.track_id]).total_seconds() < min_track_seconds:
                continue

            final_crop = cand.best_crop if cand.best_crop is not None else crop
            if final_crop is None:
                continue

            hist = _compute_appearance_hist(frame, result.bbox)
            matched_sig = self._match_reported_signature(frame, result.bbox, now, hist)
            if matched_sig is not None:
                # Same physical person re-acquired under a new track_id: suppress duplicate upload.
                self._reported[result.track_id] = now
                self._track_alias[result.track_id] = matched_sig.track_id
                matched_sig.bbox = [float(v) for v in result.bbox]
                matched_sig.last_seen = now
                self._candidate.pop(result.track_id, None)
                self.last_suppressed_aliases.append((int(result.track_id), matched_sig.violation_code))
                continue

            self._reported[result.track_id] = now
            self._reported_signatures[result.track_id] = _ReportedSignature(
                track_id=int(result.track_id),
                violation_code=status,
                bbox=[float(v) for v in result.bbox],
                last_seen=now,
                hist=hist,
            )
            self._candidate.pop(result.track_id, None)
            events.append(ViolationEvent(
                event_id=str(uuid.uuid4()),
                track_id=int(result.track_id),
                violation_code=status,
                occurred_at=now,
                uniform_confidence=vote.uniform_confidence,
                card_confidence=vote.card_confidence,
                crop=final_crop,
            ))
        return events

    def _forget_old(self, now: datetime):
        expired = [track_id for track_id, seen in self._reported.items()
                   if (now - seen).total_seconds() > self.dedup_seconds]
        for track_id in expired:
            del self._reported[track_id]
            self._track_alias.pop(track_id, None)
        reid_window = self._reid_window()
        expired_sigs = [track_id for track_id, sig in self._reported_signatures.items()
                        if (now - sig.last_seen).total_seconds() > reid_window]
        for track_id in expired_sigs:
            del self._reported_signatures[track_id]
        gone = [track_id for track_id, seen in self._last_seen.items()
                if (now - seen).total_seconds() > self.dedup_seconds]
        for track_id in gone:
            del self._last_seen[track_id]
            self._first_seen.pop(track_id, None)
            self._candidate.pop(track_id, None)
