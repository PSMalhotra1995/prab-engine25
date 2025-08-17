
# PRAB Engine v25 — CUH Branding (Locked Rules)

**Locked behaviour (v25):**
- Two-step flow
  1) **Summary + Missing Information Required** (only if it changes management). **No triage, no plan** here.
  2) When complete → **Summary + Triage Status – 🔴/🟠/🟢 + Plan**.
- Ask only for information that changes management:
  - Infection bundle only if infection/abscess/discitis/wound infection suspected.
  - Pre-op bundle (FBC, coag, U&E, G&S) only if operative management considered.
  - DOAC last dose/time only if operative path considered.
- Anonymous workflow (no name/gender prompts).
- Concise registrar-style **Imaging summary** (≤2 lines).
- Triage line appears only with plan; exact format: `Triage Status – <icon>`.

## Run
```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```
