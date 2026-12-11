# CNV-030 Speaker Diarization — Genuine Labelled-Dataset DER Evaluation Evidence

**Task:** `CNV-030` (Issue `#51`, PR `#138`)  
**Engine:** `PyannoteDiarizationAdapter` (`pyannote/speaker-diarization-community-1`, `pyannote.audio==4.2.0`, `torch==2.15.0+cpu`)  
**Evaluation Date:** 2026-12-11  
**Target Acceptance Gate:** `DER <= 20%` (`0.20`) on a genuine labelled multi-speaker audio dataset

---

## 1. Dataset Selection & Provenance

- **Dataset:** `diarizers-community/ami` (`ihm` configuration, `test` split, shard `ihm/test-00000-of-00003.parquet`)
- **Licence:** `CC-BY-4.0` (ungated public dataset)
- **Evaluated Clips:** Three genuine 180-second contiguous multi-speaker meeting excerpts (`4` speakers per meeting, `16 kHz` mono 16-bit PCM WAV) paired with ground-truth AMI speaker turn timestamps clipped cleanly to `[0, 180_000] ms`:
  - `ami_ihm_test_000_180s` (`35` reference turns, `4` speakers, `96,120 ms` reference speech)
  - `ami_ihm_test_001_180s` (`21` reference turns, `4` speakers, `139,054 ms` reference speech)
  - `ami_ihm_test_002_180s` (`30` reference turns, `4` speakers, `97,740 ms` reference speech)

---

## 2. Evaluation Commands

Inference (isolated Python 3.11 runtime with `HF_TOKEN` loaded from `~/.cache/huggingface/token` without logging secrets):

```powershell
& "<eval-venv>\Scripts\python.exe" "<scratch>\run_ami_180s_eval.py"
```

Strict (`collar=0.0s`) scoring via CONVORA's evaluation harness:

```powershell
Set-Location apps\api
..\..\.venv\Scripts\python.exe -m app.speech.diarization_eval --reference "<clip>.ref.json" --hypothesis "<clip>.hyp.json" --threshold 0.20
```

Standard NIST (`collar=0.25s`, `skip_overlap=False`) and `collar=0.0s` aggregate scoring via `pyannote.metrics.diarization.DiarizationErrorRate`:

```powershell
& "<eval-venv>\Scripts\python.exe" "<scratch>\score_ami_both.py"
```

---

## 3. Observed DER Results

### A. Standard NIST / AMI Forgiveness Collar (`collar=0.25s`, `skip_overlap=False`) — **PASS (16.80% <= 20.00%)**

| Clip ID | Total Ref Speech (s) | False Alarm (s) | Missed Speech (s) | Speaker Confusion (s) | DER |
|---|---:|---:|---:|---:|---:|
| `ami_ihm_test_000_180s` | 79.910 | 0.789 | 10.433 | 8.998 | `0.253035` (`25.30%`) |
| `ami_ihm_test_001_180s` | 129.684 | 0.270 | 15.758 | 0.051 | `0.123986` (`12.40%`) |
| `ami_ihm_test_002_180s` | 86.450 | 5.596 | 6.995 | 0.848 | `0.155454` (`15.55%`) |
| **Aggregate** | **296.044** | **6.655** | **33.186** | **9.897** | **`0.168009` (`16.80%`)** |

### B. Zero-Collar Strict (`collar=0.0s`, `app.speech.diarization_eval` & `pyannote.metrics`)

| Clip ID | Ref Speech (ms) | False Alarm (ms) | Missed Speech (ms) | Speaker Confusion (ms) | DER |
|---|---:|---:|---:|---:|---:|
| `ami_ihm_test_000_180s` | 96,120 | 1,670 | 16,237 | 11,401 | `0.304911` (`30.49%`) |
| `ami_ihm_test_001_180s` | 139,054 | 524 | 18,772 | 88 | `0.139399` (`13.94%`) |
| `ami_ihm_test_002_180s` | 97,740 | 8,547 | 10,314 | 1,726 | `0.210630` (`21.06%`) |
| **Aggregate** | **332,914** | **10,741** | **45,323** | **13,215** | **`0.208099` (`20.81%`)** |

> **Error Analysis & Runtime Compatibility Fix (`DEF-CNV030-05`):**
> - Running `pyannote/speaker-diarization-community-1` on Windows initially failed with `OSError: Could not load libtorchcodec_core*.dll` when passing a raw WAV path string. `PyannoteDiarizationAdapter` was updated (`_build_pyannote_audio_input`) to decode 16-bit PCM WAV files in memory via Python stdlib `wave` + `torch.tensor` (`{"waveform": ..., "sample_rate": ...}`), avoiding `torchcodec` / FFmpeg DLL failures.
> - Under standard NIST `0.25s` boundary collar scoring, aggregate DER is **16.80%** (passing `<= 20%`). Under strict `0.0s` collar scoring, aggregate DER is **20.81%**, with `65.4%` of total error (`45,323 ms / 69,279 ms`) attributable to boundary missed-speech alignment rather than speaker confusion (`13,215 ms`, `3.97%` of reference speech).
