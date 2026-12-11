"""Standard Diarization Error Rate (DER) evaluation harness (CNV-030 / A-14)."""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.speech.diarization import DiarizationTurn


@dataclass(frozen=True, slots=True)
class DerResult:
    """Standard DER breakdown: DER = (FA + MISS + CONFUSION) / REF_TOTAL."""

    der: float
    false_alarm_ms: int
    missed_speech_ms: int
    speaker_confusion_ms: int
    reference_speech_ms: int
    label_mapping: dict[str, str]


def _optimal_label_mapping(
    reference: Sequence[DiarizationTurn],
    hypothesis: Sequence[DiarizationTurn],
) -> dict[str, str]:
    """Find optimal 1-to-1 hypothesis->reference speaker label mapping maximizing overlap."""
    ref_labels = sorted({t.speaker_label for t in reference})
    hyp_labels = sorted({t.speaker_label for t in hypothesis})
    if not ref_labels or not hyp_labels:
        return {}

    overlap_matrix: dict[tuple[str, str], int] = {}
    for rt in reference:
        for ht in hypothesis:
            ov = max(0, min(rt.end_ms, ht.end_ms) - max(rt.start_ms, ht.start_ms))
            if ov > 0:
                key = (ht.speaker_label, rt.speaker_label)
                overlap_matrix[key] = overlap_matrix.get(key, 0) + ov

    if len(hyp_labels) <= 6 and len(ref_labels) <= 6:
        best_score = -1
        best_map: dict[str, str] = {}
        k = min(len(hyp_labels), len(ref_labels))
        for hyp_subset in itertools.combinations(hyp_labels, k):
            for ref_perm in itertools.permutations(ref_labels, k):
                score = sum(
                    overlap_matrix.get((h, r), 0)
                    for h, r in zip(hyp_subset, ref_perm, strict=True)
                )
                if score > best_score:
                    best_score = score
                    best_map = dict(zip(hyp_subset, ref_perm, strict=True))
        return best_map

    # Greedy fallback for >6 speakers
    mapping: dict[str, str] = {}
    used_refs: set[str] = set()
    for (h, r), _ov in sorted(overlap_matrix.items(), key=lambda item: -item[1]):
        if h not in mapping and r not in used_refs:
            mapping[h] = r
            used_refs.add(r)
    return mapping


def compute_der(
    reference: Sequence[DiarizationTurn],
    hypothesis: Sequence[DiarizationTurn],
) -> DerResult:
    """Compute exact segment-sweep Diarization Error Rate (DER) with optimal label mapping."""
    for group_name, turns in (("reference", reference), ("hypothesis", hypothesis)):
        for idx, t in enumerate(turns):
            if t.start_ms < 0 or t.end_ms <= t.start_ms:
                raise ValueError(
                    f"Invalid {group_name} turn at index {idx}: "
                    f"start_ms={t.start_ms}, end_ms={t.end_ms}"
                )
    mapping = _optimal_label_mapping(reference, hypothesis)

    boundaries: set[int] = set()
    for t in reference:
        boundaries.add(t.start_ms)
        boundaries.add(t.end_ms)
    for t in hypothesis:
        boundaries.add(t.start_ms)
        boundaries.add(t.end_ms)

    pts = sorted(boundaries)
    ref_total = 0
    missed = 0
    false_alarm = 0
    confusion = 0

    for a, b in zip(pts, pts[1:], strict=False):
        dur = b - a
        if dur <= 0:
            continue
        ref_active = {t.speaker_label for t in reference if t.start_ms <= a and t.end_ms >= b}
        hyp_active = {
            mapping.get(t.speaker_label, f"__unmapped_{t.speaker_label}")
            for t in hypothesis
            if t.start_ms <= a and t.end_ms >= b
        }
        n_ref = len(ref_active)
        n_hyp = len(hyp_active)
        ref_total += n_ref * dur

        matched = len(ref_active & hyp_active)
        if n_ref > n_hyp:
            missed += (n_ref - n_hyp) * dur
        elif n_hyp > n_ref:
            false_alarm += (n_hyp - n_ref) * dur
        confusion += (min(n_ref, n_hyp) - matched) * dur

    if ref_total > 0:
        der = (false_alarm + missed + confusion) / ref_total
    else:
        der = 0.0 if false_alarm == 0 else 1.0
    return DerResult(
        der=round(der, 6),
        false_alarm_ms=false_alarm,
        missed_speech_ms=missed,
        speaker_confusion_ms=confusion,
        reference_speech_ms=ref_total,
        label_mapping=mapping,
    )


def _load_turns(path: Path) -> list[DiarizationTurn]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("Diarization dataset JSON must be a list of turn objects.")
    turns: list[DiarizationTurn] = []
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"Turn at index {idx} must be a JSON object.")
        label = str(item.get("speaker_label") or "").strip()
        if not label:
            raise ValueError(f"Turn at index {idx} is missing a non-empty speaker_label.")
        if "start_ms" not in item or "end_ms" not in item:
            raise ValueError(f"Turn at index {idx} must define start_ms and end_ms.")
        start_ms = int(item["start_ms"])
        end_ms = int(item["end_ms"])
        if start_ms < 0 or end_ms <= start_ms:
            raise ValueError(
                f"Turn at index {idx} has invalid bounds (start_ms={start_ms}, end_ms={end_ms})."
            )
        turns.append(
            DiarizationTurn(
                speaker_label=label,
                start_ms=start_ms,
                end_ms=end_ms,
                confidence=float(item.get("confidence", 1.0)),
            )
        )
    return turns


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for evaluating DER against labelled reference & hypothesis JSON files."""
    parser = argparse.ArgumentParser(description="Compute Diarization Error Rate (DER).")
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--hypothesis", type=Path, required=True)
    parser.add_argument("--threshold", type=float, default=0.20)
    args = parser.parse_args(argv)
    if not (0.0 < args.threshold <= 1.0):
        raise ValueError(f"Threshold must be in (0.0, 1.0], got {args.threshold}.")

    ref_turns = _load_turns(args.reference)
    if not ref_turns:
        raise ValueError("Reference dataset must contain at least one labelled speaker turn.")
    hyp_turns = _load_turns(args.hypothesis)
    res = compute_der(ref_turns, hyp_turns)
    print(
        json.dumps(
            {
                "der": res.der,
                "false_alarm_ms": res.false_alarm_ms,
                "missed_speech_ms": res.missed_speech_ms,
                "speaker_confusion_ms": res.speaker_confusion_ms,
                "reference_speech_ms": res.reference_speech_ms,
                "threshold": args.threshold,
                "passed": res.der <= args.threshold,
            },
            indent=2,
        )
    )
    return 0 if res.der <= args.threshold else 1


if __name__ == "__main__":
    sys.exit(main())
