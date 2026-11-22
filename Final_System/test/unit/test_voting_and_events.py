from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

import ai.config as my_config
from ai.classifier import Prediction
from ai.pipeline import PipelineResult
from ai.temporal_voting import TemporalVoting, VotingResult
from ai.violation_events import ViolationEventDetector, combined_status, crop_evidence
from ai.my_utils import Utils


@pytest.fixture(autouse=True)
def default_config(monkeypatch):
    monkeypatch.setattr(my_config, "VOTING_THREDSHOLD", 5)
    monkeypatch.setattr(my_config, "VIOLATION_RATIO", 0.6)
    monkeypatch.setattr(my_config, "CLASSIFY_CONF", 0.4)
    monkeypatch.setattr(my_config, "LABEL_HOLD_SECONDS", 0.0)
    monkeypatch.setattr(my_config, "HYSTERESIS_MARGIN", 0.0)
    monkeypatch.setattr(my_config, "MIN_PERSON_HEIGHT_RATIO", 0.25)
    monkeypatch.setattr(my_config, "MISSING_COUNTER_THRESHOLD", 3)
    monkeypatch.setattr(my_config, "LEN_HISTORY", 10)
    # Older event tests check other rules; the stability gate has its own tests below.
    monkeypatch.setattr(my_config, "EVENT_STABLE_SECONDS", 0)
    monkeypatch.setattr(my_config, "EVENT_MIN_VOTES", 0)


def result(track_id, uniform, card, conf=0.9, bbox=(10, 10, 110, 210)):
    return PipelineResult(track_id=track_id, bbox=list(bbox), uniform_prediction=Prediction(uniform, conf),
                          card_prediction=Prediction(card, conf))


def feed(voting, frames, now=None):
    for frame in frames:
        voting.update(frame)
    return voting.vote(now=now)


def test_waiting_until_minimum_frames():
    voting = TemporalVoting()
    votes = feed(voting, [[result(1, "Non_Uniform", "No_Card")]] * 4)
    assert votes[1].uniform_label == "Waiting" and votes[1].card_label == "Waiting"
    votes = feed(voting, [[result(1, "Non_Uniform", "No_Card")]])
    assert votes[1].uniform_label == "Non_Uniform" and votes[1].card_label == "No_Card"


def test_majority_ratio_prevents_false_alarm():
    """Old rule flagged 'Uniform' with only 7/20 votes; now a violation needs >= 60% of frames."""
    voting = TemporalVoting()
    frames = [[result(1, "Non_Uniform", "Card")]] * 5 + [[result(1, "Uniform", "Card")]] * 5
    votes = feed(voting, frames)
    assert votes[1].uniform_label == "Uniform"  # 50% violation < 60% -> no violation
    # Window of 10 now holds 4 Uniform + 6 Non_Uniform -> 60% -> violation.
    votes = feed(voting, [[result(1, "Non_Uniform", "Card")]] * 6)
    assert votes[1].uniform_label == "Non_Uniform"


def uniform_only(label, conf):
    return PipelineResult(
        track_id=1,
        bbox=[10, 10, 110, 210],
        uniform_prediction=Prediction(label, conf),
        card_prediction=Prediction("Card", 0.9),
    )


def test_uniform_confidence_threshold_demotes_low_conf_uniform_and_keeps_non_uniform():
    voting = TemporalVoting()
    # Uniform with conf < CLASSIFY_CONF (0.4) is turned into Non_Uniform in the queue
    votes = feed(voting, [[uniform_only("Uniform", 0.2)]] * 5)
    assert votes[1].uniform_label == "Non_Uniform"
    assert votes[1].matched_count == 5

    # Non_Uniform stays Non_Uniform regardless of its confidence
    voting.reset()
    votes = feed(voting, [[uniform_only("Non_Uniform", 0.2)]] * 5)
    assert votes[1].uniform_label == "Non_Uniform"
    assert votes[1].matched_count == 5

    # Uniform with conf >= CLASSIFY_CONF (0.4) stays Uniform in the queue
    voting.reset()
    votes = feed(voting, [[uniform_only("Uniform", 0.7)]] * 5)
    assert votes[1].uniform_label == "Uniform"
    assert votes[1].matched_count == 5


def test_uncertain_uniform_votes_do_not_hide_violation(monkeypatch):
    monkeypatch.setattr(my_config, "CLASSIFY_CONF", 0.6)
    voting = TemporalVoting()
    # Uncertain Uniform (0.55 < 0.6) counts as Non_Uniform, so every frame is a violation vote
    frames = [[uniform_only("Non_Uniform", 0.65)], [uniform_only("Uniform", 0.55)]] * 5
    votes = feed(voting, frames)
    assert votes[1].uniform_label == "Non_Uniform"
    assert len(voting.uniform_histories[1]) == 10
    assert all(label == "Non_Uniform" for label, _ in voting.uniform_histories[1])


def test_label_hold_seconds_prevents_rapid_class_switching(monkeypatch):
    monkeypatch.setattr(my_config, "LABEL_HOLD_SECONDS", 5.0)
    monkeypatch.setattr(my_config, "HYSTERESIS_MARGIN", 0.0)
    voting = TemporalVoting()

    # Initially decide Non_Uniform at t = 100.0
    votes = feed(voting, [[result(1, "Non_Uniform", "Card")]] * 5, now=100.0)
    assert votes[1].uniform_label == "Non_Uniform"

    # Feed 10 Uniform frames at t = 102.0 (only 2s elapsed, < 5.0s hold duration)
    # The queue is now 100% Uniform, but label MUST remain Non_Uniform due to hold timer
    votes = feed(voting, [[result(1, "Uniform", "Card")]] * 10, now=102.0)
    assert votes[1].uniform_label == "Non_Uniform"

    # At t = 106.0 (> 5.0s elapsed), voting now allows flipping to Uniform
    votes = voting.vote(now=106.0)
    assert votes[1].uniform_label == "Uniform"


def test_hysteresis_margin_prevents_boundary_flicker(monkeypatch):
    monkeypatch.setattr(my_config, "LABEL_HOLD_SECONDS", 0.0)
    monkeypatch.setattr(my_config, "VIOLATION_RATIO", 0.60)
    monkeypatch.setattr(my_config, "HYSTERESIS_MARGIN", 0.20)
    monkeypatch.setattr(my_config, "LEN_HISTORY", 10)
    monkeypatch.setattr(my_config, "VOTING_THREDSHOLD", 5)
    voting = TemporalVoting()

    # 6 Non_Uniform + 4 Uniform = 60% violation -> Non_Uniform
    frames = [[result(1, "Non_Uniform", "Card")]] * 6 + [[result(1, "Uniform", "Card")]] * 4
    votes = feed(voting, frames)
    assert votes[1].uniform_label == "Non_Uniform"

    # Now change window to 5 Non_Uniform + 5 Uniform (50% violation)
    # 50% < base ratio 60%, but > (60% - 20% = 40%) -> Hysteresis keeps Non_Uniform!
    voting.reset()
    frames = [[result(1, "Non_Uniform", "Card")]] * 6
    feed(voting, frames)
    # Feed 1 Uniform so history has 5 Non_Uniform + 1 Uniform... let's feed exact pattern:
    voting.reset()
    frames = [[result(1, "Non_Uniform", "Card")]] * 7
    feed(voting, frames)
    # Then push 5 Uniforms: history has 5 Uniform + 5 Non_Uniform (50% violation)
    votes = feed(voting, [[result(1, "Uniform", "Card")]] * 5)
    assert votes[1].uniform_label == "Non_Uniform"

    # Only when violation drops to <= 40% (e.g. 7 Uniform + 3 Non_Uniform = 30%) does it flip
    votes = feed(voting, [[result(1, "Uniform", "Card")]] * 3)
    assert votes[1].uniform_label == "Uniform"


def test_min_person_height_ratio_skips_distant_person(monkeypatch):
    monkeypatch.setattr(my_config, "MIN_PERSON_HEIGHT_RATIO", 0.25)
    frame_shape = (1080, 1920, 3)

    # Distant person: height 150px / 1080px = 0.138 < 0.25 -> False
    far_bbox = [100, 100, 200, 250]
    assert Utils.is_person_large_enough(frame_shape, far_bbox) is False

    # Close person: height 400px / 1080px = 0.370 >= 0.25 -> True
    close_bbox = [100, 100, 400, 500]
    assert Utils.is_person_large_enough(frame_shape, close_bbox) is True


def test_track_removed_after_missing_frames_and_reset():
    voting = TemporalVoting()
    feed(voting, [[result(1, "Uniform", "Card")]] * 5)
    feed(voting, [[]] * 3)
    assert 1 not in voting.vote()
    feed(voting, [[result(2, "Uniform", "Card")]])
    voting.reset()
    assert voting.vote() == {} and voting.card_histories == {}


def test_combined_status_four_states():
    assert combined_status("Uniform", "Card") == "COMPLIANT"
    assert combined_status("Non_Uniform", "Card") == "UNIFORM"
    assert combined_status("Uniform", "No_Card") == "NO_CARD"
    assert combined_status("Non_Uniform", "No_Card") == "BOTH"
    assert combined_status("Waiting", "No_Card") is None


def _frame():
    rng = np.random.default_rng(0)
    return rng.integers(0, 255, size=(480, 640, 3), dtype=np.uint8)


def test_crop_evidence_validation():
    frame = _frame()
    crop = crop_evidence(frame, (100, 100, 200, 300))
    assert crop is not None and crop.shape[0] > 200 and crop.shape[1] > 100
    assert crop_evidence(frame, (100, 100, 110, 110)) is None  # too small
    assert crop_evidence(np.zeros((480, 640, 3), np.uint8), (100, 100, 200, 300)) is None  # blank frame
    assert crop_evidence(None, (1, 2, 3, 4)) is None
    assert crop_evidence(frame, (200, 200, 100, 100)) is None  # inverted box


def _row_frame():
    # Each row stores its own index so a crop reveals which rows it covers
    rows = np.arange(480, dtype=np.uint16).reshape(480, 1, 1) % 256
    return np.broadcast_to(rows, (480, 640, 3)).astype(np.uint8).copy()


def test_crop_uniform_region_skips_head_for_full_body(monkeypatch):
    monkeypatch.setattr(my_config, "UNIFORM_CROP_TOP", 0.2)
    monkeypatch.setattr(my_config, "UNIFORM_CROP_BOTTOM", 0.85)
    crop = Utils.crop_uniform_region(_row_frame(), [100, 100, 200, 300])
    assert crop.shape[:2] == (130, 100)  # rows 140..269 of a 200px tall person
    assert crop[0, 0, 0] == 140


def test_crop_uniform_region_uses_truncated_ratios_at_bottom_edge(monkeypatch):
    monkeypatch.setattr(my_config, "UNIFORM_CROP_TOP_TRUNCATED", 0.3)
    monkeypatch.setattr(my_config, "UNIFORM_CROP_BOTTOM_TRUNCATED", 1.0)
    crop = Utils.crop_uniform_region(_row_frame(), [100, 80, 300, 480])
    assert crop.shape[:2] == (280, 200)  # rows 200..479: head excluded, torso kept to the frame edge
    assert crop[0, 0, 0] == 200


def test_crop_uniform_region_handles_degenerate_boxes():
    frame = _row_frame()
    assert Utils.crop_uniform_region(frame, [700, 500, 800, 600]).size == 0  # fully outside
    assert Utils.crop_uniform_region(frame, [200, 200, 100, 100]).size == 0  # inverted box
    assert Utils.crop_uniform_region(frame, [-50, -50, 100, 600]).size > 0  # clamped to frame


def test_event_detector_reports_once_per_track_and_respects_dedup_window():
    voting = TemporalVoting()
    detector = ViolationEventDetector(dedup_seconds=60)
    frame = _frame()
    now = datetime(2026, 10, 13, 8, 0, tzinfo=timezone(timedelta(hours=7)))
    events = []
    for index in range(8):
        frame_results = [result(1, "Non_Uniform", "No_Card"), result(2, "Uniform", "Card", bbox=(300, 50, 400, 300))]
        voting.update(frame_results)
        events += detector.process(frame, frame_results, voting.vote(), now + timedelta(seconds=index))
    assert len(events) == 1
    event = events[0]
    assert event.track_id == 1 and event.violation_code == "BOTH" and event.crop.size > 0
    assert 0.0 < event.uniform_confidence <= 1.0
    # Track disappears for longer than the window -> may be reported again.
    later = now + timedelta(minutes=5)
    frame_results = [result(1, "Non_Uniform", "No_Card")]
    events = detector.process(frame, frame_results, voting.vote(), later)
    assert len(events) == 1


def test_no_event_for_compliant_or_waiting():
    voting = TemporalVoting()
    detector = ViolationEventDetector()
    frame = _frame()
    now = datetime.now(timezone.utc)
    frame_results = [result(1, "Uniform", "Card")]
    for _ in range(6):
        voting.update(frame_results)
    assert detector.process(frame, frame_results, voting.vote(), now) == []
    fresh = TemporalVoting()
    fresh.update([result(5, "Non_Uniform", "No_Card")])
    assert detector.process(frame, [result(5, "Non_Uniform", "No_Card")], fresh.vote(), now) == []


def test_event_waits_until_track_was_visible_long_enough(monkeypatch):
    monkeypatch.setattr(my_config, "EVENT_MIN_TRACK_SECONDS", 3)
    voting = TemporalVoting()
    detector = ViolationEventDetector(dedup_seconds=60)
    frame = _frame()
    now = datetime(2026, 10, 13, 8, 0, tzinfo=timezone.utc)
    reported_at = []
    for index in range(8):
        frame_results = [result(1, "Non_Uniform", "No_Card")]
        voting.update(frame_results)
        if detector.process(frame, frame_results, voting.vote(), now + timedelta(seconds=index)):
            reported_at.append(index)
    # Voting decides at the 5th frame (index 4), which is already 4 s after the track appeared.
    assert reported_at == [4]

    monkeypatch.setattr(my_config, "EVENT_MIN_TRACK_SECONDS", 6)
    detector.reset()
    voting.reset()
    reported_at = []
    for index in range(8):
        frame_results = [result(1, "Non_Uniform", "No_Card")]
        voting.update(frame_results)
        if detector.process(frame, frame_results, voting.vote(), now + timedelta(seconds=index)):
            reported_at.append(index)
    assert reported_at == [6]


# ---------------------------------------------------------------- stability gate
def _card_flip_frames():
    """Card vote is noisy at first (decides Card -> UNIFORM), then settles on No_Card (-> BOTH)."""
    cards = ["Card", "Card", "Card", "No_Card", "No_Card"] + ["No_Card"] * 8
    return [[result(1, "Non_Uniform", card)] for card in cards]


def _run(detector, frames, start):
    voting = TemporalVoting()
    events = []
    for index, frame_results in enumerate(frames):
        voting.update(frame_results)
        for event in detector.process(_frame(), frame_results, voting.vote(), start + timedelta(seconds=index)):
            events.append((index, event))
    return events


def test_early_unstable_status_is_not_sent_and_final_status_wins():
    start = datetime(2026, 11, 8, 8, 0, tzinfo=timezone.utc)
    # Old behaviour (no gate): the early UNIFORM decision is what the API receives.
    old = _run(ViolationEventDetector(dedup_seconds=60, stable_seconds=0, min_votes=0), _card_flip_frames(), start)
    assert [event.violation_code for _, event in old] == ["UNIFORM"]
    # With the gate: one event only, and it carries the settled status BOTH.
    new = _run(ViolationEventDetector(dedup_seconds=60, stable_seconds=3, min_votes=5), _card_flip_frames(), start)
    assert [event.violation_code for _, event in new] == ["BOTH"]
    # Status became BOTH at index 7 -> confirmed 3 s later.
    assert new[0][0] == 10


def _vote(uniform, card, votes=10):
    return VotingResult(label=uniform, matched_count=votes, uniform_label=uniform, card_label=card,
                        uniform_confidence=0.9, card_confidence=0.9, uniform_votes=votes, card_votes=votes)


def test_oscillating_status_never_produces_an_event():
    detector = ViolationEventDetector(dedup_seconds=60, stable_seconds=3, min_votes=0)
    start = datetime(2026, 11, 8, 8, 0, tzinfo=timezone.utc)
    frame_results = [result(1, "Non_Uniform", "Card")]
    for index in range(12):
        card = "Card" if index % 2 == 0 else "No_Card"
        votes = {1: _vote("Non_Uniform", card)}
        assert detector.process(_frame(), frame_results, votes, start + timedelta(seconds=index)) == []


def test_stable_status_is_sent_with_crop_from_confirming_frame():
    detector = ViolationEventDetector(dedup_seconds=60, stable_seconds=3, min_votes=0)
    start = datetime(2026, 11, 8, 8, 0, tzinfo=timezone.utc)
    reported = []
    for index in range(6):
        frame = _frame()
        frame[:, :] = index * 10 + 5  # every frame has a distinct base colour
        frame[0:40, :] = 255            # keep the crop non-trivial (std > 2)
        votes = {1: _vote("Uniform", "No_Card")}
        for event in detector.process(frame, [result(1, "Uniform", "No_Card")], votes, start + timedelta(seconds=index)):
            reported.append((index, event))
    assert len(reported) == 1
    index, event = reported[0]
    assert index == 3 and event.violation_code == "NO_CARD"
    assert int(event.crop[-1, -1, 0]) == index * 10 + 5


def test_not_enough_votes_blocks_the_event():
    detector = ViolationEventDetector(dedup_seconds=60, stable_seconds=0, min_votes=10)
    now = datetime(2026, 11, 8, 8, 0, tzinfo=timezone.utc)
    votes = {1: _vote("Non_Uniform", "No_Card", votes=9)}
    assert detector.process(_frame(), [result(1, "Non_Uniform", "No_Card")], votes, now) == []
    votes = {1: _vote("Non_Uniform", "No_Card", votes=10)}
    assert len(detector.process(_frame(), [result(1, "Non_Uniform", "No_Card")], votes, now)) == 1


def test_compliant_in_between_restarts_the_stability_timer():
    detector = ViolationEventDetector(dedup_seconds=60, stable_seconds=3, min_votes=0)
    start = datetime(2026, 11, 8, 8, 0, tzinfo=timezone.utc)
    sequence = [("Non_Uniform", "Card")] * 2 + [("Uniform", "Card")] + [("Non_Uniform", "Card")] * 4
    reported = []
    for index, (uniform, card) in enumerate(sequence):
        votes = {1: _vote(uniform, card)}
        if detector.process(_frame(), [result(1, uniform, card)], votes, start + timedelta(seconds=index)):
            reported.append(index)
    # Timer restarts at index 3 (after the compliant frame) -> sent at index 6.
    assert reported == [6]


# ---------------------------------------------------------------- convergence, best-frame & multi-layer dedup
def _person_frame(bbox=(200, 100, 320, 380), shirt_bgr=(30, 30, 210), seed=42):
    """Create a 480x640 frame with a distinct textured shirt inside bbox for Re-ID & sharpness tests."""
    rng = np.random.default_rng(seed)
    frame = rng.integers(10, 40, size=(480, 640, 3), dtype=np.uint8)
    x1, y1, x2, y2 = bbox
    bh = y2 - y1
    bw = x2 - x1
    # Paint textured shirt across torso region so Laplacian variance & HSV histogram are well-defined.
    ty1, ty2 = max(0, y1 + int(bh * 0.10)), min(480, y1 + int(bh * 0.70))
    tx1, tx2 = max(0, x1), min(640, x2)
    shirt_patch = np.empty((ty2 - ty1, tx2 - tx1, 3), dtype=np.uint8)
    shirt_patch[:, :] = shirt_bgr
    noise = rng.integers(-15, 16, size=shirt_patch.shape, dtype=np.int16)
    shirt_patch = np.clip(shirt_patch.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    # Add crisp horizontal stripe texture for sharpness
    if shirt_patch.shape[0] >= 12 and bw >= 20:
        shirt_patch[::6, :] = np.clip(shirt_patch[::6, :].astype(np.int16) + 35, 0, 255).astype(np.uint8)
    frame[ty1:ty2, tx1:tx2] = shirt_patch
    return frame


def test_tail_convergence_blocks_early_distant_noise_turning_compliant(monkeypatch):
    monkeypatch.setattr(my_config, "LEN_HISTORY", 10)
    monkeypatch.setattr(my_config, "VOTING_THREDSHOLD", 6)
    monkeypatch.setattr(my_config, "VIOLATION_RATIO", 0.6)
    monkeypatch.setattr(my_config, "HYSTERESIS_MARGIN", 0.2)
    monkeypatch.setattr(my_config, "LABEL_HOLD_SECONDS", 0.0)
    monkeypatch.setattr(my_config, "EVENT_TAIL_FRAMES", 4)
    monkeypatch.setattr(my_config, "EVENT_TAIL_MIN_RATIO", 0.75)

    voting = TemporalVoting()
    detector = ViolationEventDetector(dedup_seconds=600, stable_seconds=2, min_votes=10, stable_frames=3)
    start = datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc)
    # 6 distant noisy frames -> locked as Non_Uniform/No_Card, then 10 close-up compliant frames.
    sequence = [("Non_Uniform", "No_Card")] * 6 + [("Uniform", "Card")] * 10
    events = []
    for index, (u_lbl, c_lbl) in enumerate(sequence):
        fr = [result(1, u_lbl, c_lbl)]
        voting.update(fr)
        votes = voting.vote(now=100.0 + index)
        events.extend(detector.process(_person_frame(), fr, votes, start + timedelta(seconds=index)))
    assert events == []


def test_tail_convergence_waits_for_both_to_settle_as_uniform_only(monkeypatch):
    monkeypatch.setattr(my_config, "LEN_HISTORY", 10)
    monkeypatch.setattr(my_config, "VOTING_THREDSHOLD", 6)
    monkeypatch.setattr(my_config, "VIOLATION_RATIO", 0.6)
    monkeypatch.setattr(my_config, "HYSTERESIS_MARGIN", 0.2)
    monkeypatch.setattr(my_config, "LABEL_HOLD_SECONDS", 0.0)
    monkeypatch.setattr(my_config, "EVENT_TAIL_FRAMES", 4)
    monkeypatch.setattr(my_config, "EVENT_TAIL_MIN_RATIO", 0.75)

    voting = TemporalVoting()
    detector = ViolationEventDetector(dedup_seconds=600, stable_seconds=2, min_votes=10, stable_frames=3)
    start = datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc)
    # Early frames missed the card -> settled as Non_Uniform + Card (UNIFORM only) once closer.
    sequence = [("Non_Uniform", "No_Card")] * 6 + [("Non_Uniform", "Card")] * 10
    events = []
    for index, (u_lbl, c_lbl) in enumerate(sequence):
        fr = [result(1, u_lbl, c_lbl)]
        voting.update(fr)
        votes = voting.vote(now=100.0 + index)
        events.extend(detector.process(_person_frame(), fr, votes, start + timedelta(seconds=index)))
    assert len(events) == 1
    assert events[0].violation_code == "UNIFORM"


def test_reid_suppresses_duplicate_upload_on_track_id_switch(monkeypatch):
    monkeypatch.setattr(my_config, "EVENT_REID_WINDOW_SECONDS", 20)
    monkeypatch.setattr(my_config, "EVENT_REID_HIST_THRESHOLD", 0.72)
    monkeypatch.setattr(my_config, "EVENT_REID_MAX_CENTER_DIST", 0.35)

    detector = ViolationEventDetector(dedup_seconds=600, stable_seconds=2, min_votes=5, stable_frames=3)
    start = datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc)
    bbox1 = (200, 100, 320, 380)
    bbox2 = (218, 104, 338, 384)
    frame1 = _person_frame(bbox=bbox1, shirt_bgr=(30, 30, 210), seed=1)
    frame2 = _person_frame(bbox=bbox2, shirt_bgr=(32, 28, 212), seed=2)

    events = []
    # Track 1 confirms violation across 4 frames (t=0..3s)
    for idx in range(4):
        fr = [result(1, "Non_Uniform", "Card", bbox=bbox1)]
        votes = {1: _vote("Non_Uniform", "Card", votes=10)}
        events.extend(detector.process(frame1, fr, votes, start + timedelta(seconds=idx)))
    assert len(events) == 1
    assert events[0].track_id == 1

    # Tracker drops track 1 and assigns track 2 to the same nearby red-shirt person at t=5..9s
    for idx in range(5, 10):
        fr = [result(2, "Non_Uniform", "Card", bbox=bbox2)]
        votes = {2: _vote("Non_Uniform", "Card", votes=10)}
        events.extend(detector.process(frame2, fr, votes, start + timedelta(seconds=idx)))
    assert len(events) == 1
    assert (2, "UNIFORM") in detector.last_suppressed_aliases or 2 in detector._reported


def test_reid_does_not_suppress_different_person_or_different_shirt(monkeypatch):
    monkeypatch.setattr(my_config, "EVENT_REID_WINDOW_SECONDS", 20)
    monkeypatch.setattr(my_config, "EVENT_REID_HIST_THRESHOLD", 0.72)
    monkeypatch.setattr(my_config, "EVENT_REID_MAX_CENTER_DIST", 0.35)

    # Case 1: Same location shortly after, completely different shirt color -> 2 separate events
    detector = ViolationEventDetector(dedup_seconds=600, stable_seconds=2, min_votes=5, stable_frames=3)
    start = datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc)
    bbox = (200, 100, 320, 380)
    red_frame = _person_frame(bbox=bbox, shirt_bgr=(25, 25, 220), seed=3)
    blue_frame = _person_frame(bbox=bbox, shirt_bgr=(220, 35, 25), seed=4)

    events = []
    for idx in range(4):
        events.extend(detector.process(
            red_frame, [result(1, "Non_Uniform", "Card", bbox=bbox)],
            {1: _vote("Non_Uniform", "Card", votes=10)}, start + timedelta(seconds=idx),
        ))
    for idx in range(5, 9):
        events.extend(detector.process(
            blue_frame, [result(2, "Non_Uniform", "Card", bbox=bbox)],
            {2: _vote("Non_Uniform", "Card", votes=10)}, start + timedelta(seconds=idx),
        ))
    assert [e.track_id for e in events] == [1, 2]

    # Case 2: Far away spatial position with similar shirt color -> 2 separate events
    detector.reset()
    bbox_left = (40, 100, 150, 360)
    bbox_right = (460, 100, 570, 360)
    frame_left = _person_frame(bbox=bbox_left, shirt_bgr=(25, 25, 220), seed=5)
    frame_right = _person_frame(bbox=bbox_right, shirt_bgr=(25, 25, 220), seed=6)
    events_spatial = []
    for idx in range(4):
        events_spatial.extend(detector.process(
            frame_left, [result(10, "Uniform", "No_Card", bbox=bbox_left)],
            {10: _vote("Uniform", "No_Card", votes=10)}, start + timedelta(seconds=idx),
        ))
    for idx in range(4):
        events_spatial.extend(detector.process(
            frame_right, [result(11, "Uniform", "No_Card", bbox=bbox_right)],
            {11: _vote("Uniform", "No_Card", votes=10)}, start + timedelta(seconds=idx),
        ))
    assert [e.track_id for e in events_spatial] == [10, 11]


def test_best_frame_selection_prefers_unclipped_sharp_center_frame():
    detector = ViolationEventDetector(dedup_seconds=600, stable_seconds=3, min_votes=5, stable_frames=4)
    start = datetime(2026, 11, 22, 9, 0, tzinfo=timezone.utc)
    center_bbox = (220, 100, 340, 340)   # unclipped, h_ratio = 0.50
    edge_bbox = (220, 290, 340, 479)     # bottom-clipped, shifted

    center_frame = _person_frame(bbox=center_bbox, shirt_bgr=(20, 200, 20), seed=7)
    edge_frame = _person_frame(bbox=edge_bbox, shirt_bgr=(200, 20, 20), seed=8)

    events = []
    for idx in range(3):
        events.extend(detector.process(
            center_frame, [result(1, "Non_Uniform", "No_Card", bbox=center_bbox)],
            {1: _vote("Non_Uniform", "No_Card", votes=10)}, start + timedelta(seconds=idx),
        ))
    # Confirming frame is clipped at bottom edge with red shirt marker
    events.extend(detector.process(
        edge_frame, [result(1, "Non_Uniform", "No_Card", bbox=edge_bbox)],
        {1: _vote("Non_Uniform", "No_Card", votes=10)}, start + timedelta(seconds=3),
    ))
    assert len(events) == 1
    # Best crop came from the unclipped green-shirt center frames, not the edge-clipped red frame
    crop = events[0].crop
    mean_bgr = crop.mean(axis=(0, 1))
    assert mean_bgr[1] > mean_bgr[2]


def test_commit_track_freezes_labels_after_violation_sent():
    voting = TemporalVoting()
    feed(voting, [[result(1, "Non_Uniform", "No_Card")]] * 6, now=10.0)
    voting.commit_track(1, "Non_Uniform", "No_Card", 0.88, 0.92)

    # Even if later edge frames look compliant, the committed label stays locked for UI consistency
    votes = feed(voting, [[result(1, "Uniform", "Card")]] * 10, now=20.0)
    assert votes[1].uniform_label == "Non_Uniform"
    assert votes[1].card_label == "No_Card"
    assert votes[1].is_converged is True

    # Removing the missing track also cleans up committed_state
    feed(voting, [[]] * 3, now=25.0)
    assert 1 not in voting.committed_state


def test_app_process_frame_commits_track_and_preserves_reported_on_live_reset(monkeypatch):
    import queue
    import threading
    from desktop.app import App

    monkeypatch.setattr(my_config, "LEN_HISTORY", 10)
    monkeypatch.setattr(my_config, "VOTING_THREDSHOLD", 5)
    monkeypatch.setattr(my_config, "VIOLATION_RATIO", 0.6)
    monkeypatch.setattr(my_config, "HYSTERESIS_MARGIN", 0.2)
    monkeypatch.setattr(my_config, "LABEL_HOLD_SECONDS", 0.0)
    monkeypatch.setattr(my_config, "EVENT_STABLE_SECONDS", 0)
    monkeypatch.setattr(my_config, "EVENT_MIN_VOTES", 5)

    app = object.__new__(App)
    app._state_lock = threading.Lock()
    app.voting = TemporalVoting()
    app.event_detector = ViolationEventDetector(dedup_seconds=600, stable_seconds=0, min_votes=5)
    app.params = {"API_URL": "", "CAMERA_CODE": "", "CAMERA_NAME": "Cam Test"}
    app.camera_info = None
    app.recording_enabled = False
    app.recording_note = "disabled"
    app.alert_queue = queue.Queue(maxsize=50)
    app.is_running = True

    class _IdentityBrightness:
        def apply(self, frame):
            return frame

        def reset(self):
            pass

    class _StubPipeline:
        def __init__(self):
            self.u = "Non_Uniform"
            self.c = "Card"

        def run(self, frame):
            return [result(7, self.u, self.c, bbox=(200, 100, 320, 380))]

    app.brightness = _IdentityBrightness()
    app.pipeline = _StubPipeline()
    frame = _person_frame(bbox=(200, 100, 320, 380), shirt_bgr=(30, 30, 210), seed=11)

    for _ in range(5):
        _, rv = app.process_frame(frame)
    assert app.alert_queue.qsize() == 1
    assert 7 in app.voting.committed_state
    assert rv[7].uniform_label == "Non_Uniform" and rv[7].card_label == "Card"

    # Even if later frames look compliant, Desktop UI voting stays locked to the committed violation
    app.pipeline.u = "Uniform"
    for _ in range(5):
        _, rv = app.process_frame(frame)
    assert rv[7].uniform_label == "Non_Uniform"
    assert app.alert_queue.qsize() == 1

    # Resetting state while live preserves already-reported memory so track 7 is not re-sent
    app.reset_state(keep_reported=app.is_running)
    app.pipeline.u = "Non_Uniform"
    for _ in range(5):
        app.process_frame(frame)
    assert app.alert_queue.qsize() == 1
