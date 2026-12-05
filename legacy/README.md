# Legacy Prototype (`legacy/`)

This directory preserves the original single-user **Streamlit prototype** under [`streamlit_prototype/`](streamlit_prototype/) during the CONVORA AI strangler migration (`M0`–`M3`).

- **Preservation rule:** Prototype behaviour is frozen under `legacy/streamlit_prototype/tests/` (`CNV-004`). Legacy defects (`F3`–`F11`) are tracked with `@pytest.mark.xfail(strict=True)` and are remediated in the new FastAPI/React platform (`apps/api`, `apps/web`), not by silently altering legacy behaviour.
- **Run locally:**
  ```powershell
  streamlit run legacy/streamlit_prototype/app.py
  ```
- **Run characterisation tests:**
  ```powershell
  python -m pytest legacy/streamlit_prototype/tests -v -rxX
  ```
