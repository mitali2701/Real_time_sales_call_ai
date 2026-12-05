# Development Setup Guide (Windows 11)

This guide documents the **exact verified setup** for the current CONVORA AI repository (`mitali2701/Real_time_sales_call_ai`) on Windows 11.

> [!IMPORTANT]
> The repository is currently in **Milestone M0**. The legacy prototype has been moved with history preserved to `legacy/streamlit_prototype/` (`CNV-005`) and remains covered by mocked characterisation tests (`CNV-004`), alongside M0 skeletons for `apps/api/`, `apps/web/`, `infra/`, and `docs/`. Database migrations (`CNV-007`), full CI/security workflows (`CNV-006`), ADRs (`CNV-008`), and application features are **scheduled in subsequent PRs/milestones**.

---

## 1. Prerequisites

Verified tools on Windows 11:
- **Git** (`git --version`)
- **GitHub CLI** (`gh --version`, authenticated via `gh auth login`)
- **Python 3.11 – 3.13** (verified locally on `Python 3.13.17`)
- **VS Code** (`code --version`)
- **FFmpeg** (required by `openai-whisper` when decoding MP3 audio files)
- **Ollama** (optional for prototype LLM calls; install from <https://ollama.com> and pull `phi3:mini` via `ollama pull phi3:mini` if running local inference)

> [!NOTE]
> If `git` or `gh` are installed via GitHub Copilot / Visual Studio bundles rather than system-wide installers, ensure their `bin`/`cmd` directories are added to your Windows `PATH` or PowerShell profile.

---

## 2. Clone the Existing Repository

Do **not** create a new repository. Clone the existing repository into `C:\Users\ASUS\Documents\GitHub\CONVORA_AI`:

```powershell
gh repo clone mitali2701/Real_time_sales_call_ai "C:\Users\ASUS\Documents\GitHub\CONVORA_AI"
cd "C:\Users\ASUS\Documents\GitHub\CONVORA_AI"
```

Verify remote and branch:

```powershell
git remote -v
git status
```

Open in VS Code:

```powershell
code .
```

---

## 3. Virtual Environment & Dependencies

Create and activate a Python virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks script execution for the current session:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Install the prototype dependencies listed in `requirements.txt`:

```powershell
pip install -r requirements.txt
```

Current `requirements.txt` contents (6 unpinned packages):
- `streamlit`
- `openai-whisper`
- `torch`
- `sounddevice`
- `scipy`
- `numpy`

---

## 4. Environment Variables

- **Legacy (`legacy/streamlit_prototype/`):** Does **not** read environment variables or `.env` files. `legacy/streamlit_prototype/nlp/ollama_sales_engine.py` still hardcodes `OLLAMA_PATH = r"C:\Users\ASUS\AppData\Local\Programs\Ollama\ollama.exe"` and `MODEL = "phi3:mini"`.
- **Platform (`apps/api/`):** [`.env.example`](../.env.example) provides placeholder-only configuration variables. Copy `.env.example` to `.env` for local development; never commit `.env` or credentials to Git.

---

## 5. Local Run Commands

### Tracking Automation Script (Verified Working)

Regenerate [PROJECT_STATUS.md](PROJECT_STATUS.md) from live GitHub Issues and Milestones:

```powershell
python scripts/update_project_status.py
```

### Legacy Streamlit Prototype (Runnable Baseline)

Run from the repository root (`CONVORA_AI/`):

```powershell
streamlit run legacy/streamlit_prototype/app.py
```

- Internal packages (`stt`, `utils`, `nlp`, `ai_reasoning`) resolve cleanly and `audio/` is created automatically at runtime (`CNV-003`).
- External dependencies (`ollama` at the hardcoded Windows path in `legacy/streamlit_prototype/nlp/ollama_sales_engine.py`, `ffmpeg` for `.mp3` decoding) and findings `F3`–`F15` remain tracked for remediation in later milestones.

### FastAPI & Web Skeletons (`apps/api`, `apps/web`)

```powershell
# Backend API skeleton (/health, /ready stub)
uvicorn app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000

# Frontend Vite shell (from apps/web/)
npm run dev
```

---

## 6. Running Tests

Install the lightweight development test dependencies (`pytest` + `streamlit`, without pulling PyTorch/Whisper when running mocked tests):

```powershell
pip install -r legacy/streamlit_prototype/requirements-dev.txt
python -m pytest legacy/streamlit_prototype/tests -v -rxX
```

- `PASS`: Smoke and characterisation tests verifying existing behaviour with Whisper, Ollama, and `sounddevice` mocked.
- `XFAIL`: Known defects `F3`–`F11` marked `@pytest.mark.xfail(strict=True)` (deliberately tracked, not fixed in `CNV-004`/`CNV-005`; unexpected `XPASS` fails the suite).
- Automated CI runs via `.github/workflows/legacy.yml` on pull requests touching `legacy/**`.
- API skeleton checks (from `apps/api/`): `ruff check .`, `mypy app`, `pytest --cov=app --cov-fail-under=80 -v`.
- Web skeleton checks (from `apps/web/`): `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`.
- `Agile documentations/Unit_Test_Plan_v0.1.xlsx` remains as the historical 15-case manual test reference (`R-01`–`R-15` automation completes in `CNV-041`).

---

## 7. Common Windows Errors & Troubleshooting

| Error | Cause | Resolution / Tracking |
|---|---|---|
| `git` or `gh` not recognized in PowerShell | Tools not on user/system `PATH` | Add Git `cmd\` and `gh.exe` folder to Windows Environment Variables `PATH` and restart terminal |
| `ModuleNotFoundError: No module named 'stt'` | Flat `codebase/` layout vs nested package imports | Tracked in **CNV-003** (`Make the prototype runnable without behaviour change`) |
| `FileNotFoundError: [Errno 2] No such file or directory: 'audio/...'` | `audio_utils.py` / `mic_recorder.py` assume `audio/` exists | Tracked in **CNV-003** (`os.makedirs("audio", exist_ok=True)`) |
| `FileNotFoundError` for `ollama.exe` | Hardcoded path `C:\Users\ASUS\AppData\Local\Programs\Ollama\ollama.exe` | Install Ollama or wait for **CNV-023** (Ollama HTTP adapter) |
| Whisper fails on `.mp3` files | `ffmpeg` binary missing from `PATH` | Install `ffmpeg` (e.g., `winget install Gyan.FFmpeg`) and verify `ffmpeg -version` |
| `gh project list` fails with `missing required scopes [read:project]` | GitHub CLI token lacks `project` scopes | Run `gh auth refresh -s project,read:project` interactively in your terminal |
