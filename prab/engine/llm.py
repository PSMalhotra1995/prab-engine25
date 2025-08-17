
import os, re
from openai import OpenAI

def _read_rules() -> str:
    try:
        with open("prab/config/rules_aug2025.md", "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""

RULES_TEXT = _read_rules()

SYSTEM_PROMPT = f"""
You are PR.A.B — a registrar-grade neurosurgical triage assistant for CUH.
Follow the August 2025 locked rules EXACTLY. Use the structure:

- Age
- Presenting complaint + duration
- PMH
- MH (neurosurgically relevant only)
- SH (functional baseline)
- O/e
- Imaging summary (≤2 lines: key finding + key negatives)

Then EITHER:
- **Missing Information Required** (no triage/plan until resolved), OR
- **Triage Status – <icon>** and **Plan** (when information is complete).

Keep concise, neutral (no protocol names or operative directives).
Rules (for reference): {RULES_TEXT}
"""

# Heuristic keywords
INFECTION_KW = ["abscess","empyema","infection","infective","discitis","osteomyelitis","wound infection","purulent","fever","pyrexia","collection","ring-enhancing","enhancing lesion","sepsis"]
SEVERE_CUES = ["midline shift","mass effect","herniation","hydrocephalus","decline in gcs","uncal","tonsillar","compressed basal cisterns"]
OPERATIVE_TERMS = ["evacuation","decompression","craniectomy","craniotomy","burr hole","drainage","clip","coil","theatre","operative","surgery"]
BENIGN_CUES = ["small","shallow","trace","minimal","no midline shift","no mass effect","no hydrocephalus","no significant mass effect"]

def _client(api_key: str) -> OpenAI:
    return OpenAI(api_key=api_key)

def _has_full_radiology_report(t: str) -> bool:
    tlo = (t or "").lower()
    if "imaging report" in tlo or "report:" in tlo:
        return True
    terms = ["midline shift","mass effect","ventricle","cistern","extra-axial","intra-axial","sulcal","oedema","edema","contrast","enhancement","fracture","restricted diffusion","dwi","adc"]
    return sum(k in tlo for k in terms) >= 3 and len(tlo) > 300

def _focal_neuro_documented(t: str) -> bool:
    tlo = (t or "").lower()
    if any(k in tlo for k in ["no focal deficit","no focal neurology","no focal neurol","nad","pns - nad","cerebellar exam - nad"]):
        return True
    if any(k in tlo for k in ["hemiparesis","hemiplegia","aphasia","dysphasia","cranial nerve palsy","new weakness","new numbness"]):
        return True
    return False

def _infection_suspected(t: str) -> bool:
    tlo = (t or "").lower()
    return any(k in tlo for k in INFECTION_KW)

def _operative_considered(t: str) -> bool:
    """True only with explicit operative context or severe cues; conservative default otherwise."""
    tlo = (t or "").lower()
    # Conservative SDH guard: small SDH with negatives implies not operative
    if ("sdh" in tlo or "subdural" in tlo) and any(k in tlo for k in ["5 mm","5mm","≤5","<=5","6 mm","6mm"]) and any(k in tlo for k in ["no midline shift","no mass effect","no significant mass effect"]):
        return False
    if any(k in tlo for k in OPERATIVE_TERMS):
        return True
    if any(k in tlo for k in SEVERE_CUES):
        return True
    if any(k in tlo for k in BENIGN_CUES):
        return False
    return False

def build_missing_list(ref_text: str) -> list[str]:
    t = ref_text or ""
    missing = []

    # Focal neurology + full report only if not already documented
    if not _focal_neuro_documented(t):
        missing.append("Presence/absence of focal neurological deficits.")
    if not _has_full_radiology_report(t):
        missing.append("Complete radiology report (not just a summary).")

    # Infection bundle only if suspected
    if _infection_suspected(t):
        missing.extend(["CRP, WCC, temperature.", "Recent infections and blood cultures (if relevant)."])

    # Pre-op bundle only if operative pathway considered
    if _operative_considered(t):
        missing.extend([
            "FBC (Hb, WCC, platelets).",
            "Coagulation (PT, APTT, INR).",
            "U&E (Na, K+, Creatinine/eGFR).",
            "Group & Save / Crossmatch.",
        ])

    # Deduplicate preserving order
    seen = set(); dedup = []
    for x in missing:
        if x not in seen:
            dedup.append(x); seen.add(x)
    return dedup

def _neutralise_plan_language(text: str) -> str:
    reps = [
        (r"(?im)^\\s*Admit under.*$", "Requires urgent transfer to CUH for assessment +/- management"),
        (r"(?im)^\\s*Proceed to .*operat.*$", "Neurosurgical assessment +/- intervention as indicated"),
        (r"(?im)as per .*protocol", ""),
        (r"(?im)per CUH .*protocol", ""),
        (r"(?im)\\(.*protocol.*\\)", ""),
        (r"(?im)Initiate empiric .*antibiotics.*$", "Initiate empirical CNS-cover IV antibiotics after cultures"),
        (r"(?im)Start empiric .*antibiotics.*$", "Initiate empirical CNS-cover IV antibiotics after cultures"),
    ]
    out = text
    for pat, rep in reps:
        out = re.sub(pat, rep, out)
    out = re.sub(r"\\n{3,}", "\\n\\n", out)
    # Fix escaped literal '\\n' -> newline
    out = out.replace("\\\\n", "\\n")
    return out

def initial_phase_llm(api_key: str, referral_text: str) -> str:
    """Return SUMMARY + (if needed) Missing Information Required. No triage, no plan."""
    client = _client(api_key)
    resp = client.responses.create(
        model="gpt-5",
        input=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Referral text:\\n{referral_text}\\n\\nTask: Produce the SUMMARY only (no triage/plan). Keep the imaging summary ≤2 lines (key finding + key negatives). Keep concise."}
        ],
    )
    summary = resp.output_text
    summary = _neutralise_plan_language(summary)
    summary = re.sub(r"(?is)\\*\\*?\\s*plan.*", "", summary)
    summary = re.sub(r"(?is)triage.*", "", summary)

    gaps = build_missing_list(referral_text)
    if gaps:
        miss = "**Missing Information Required:**\\n" + "\\n".join(f"- {x}" for x in gaps)
        return summary.strip() + "\\n\\n" + miss + "\\n"
    else:
        return summary.strip() + "\\n\\n_Core information present. Ready to generate triage and plan._\\n"

def final_phase_llm(api_key: str, referral_text: str, referrer_update: str) -> str:
    """Return SUMMARY + Triage Status – <icon> + Plan (neutral, concise)."""
    combined = (referral_text or "") + "\\n" + (referrer_update or "")
    gaps = build_missing_list(combined)
    if gaps:
        # Still missing info → gate with initial summary
        return initial_phase_llm(api_key, combined)

    client = _client(api_key)
    resp = client.responses.create(
        model="gpt-5",
        input=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Referral text (complete):\\n{combined}\\n\\nTask: Produce SUMMARY + 'Triage Status – <icon>' + concise PLAN. Keep the imaging summary ≤2 lines."}
        ],
    )
    out = resp.output_text
    out = _neutralise_plan_language(out)

    # Normalize triage line (single icon, added once)
    lines = out.splitlines()
    triage_icon = None
    new_lines = []
    for ln in lines:
        lnl = ln.lower()
        if "triage" in lnl and any(ic in ln for ic in ["🔴","🟠","🟢"]):
            triage_icon = "🔴" if "🔴" in ln else "🟠" if "🟠" in ln else "🟢"
            continue
        new_lines.append(ln)
    if triage_icon:
        new_lines.append(f"Triage Status – {triage_icon}")
    out = "\\n".join(new_lines)
    out = out.replace("\\\\n", "\\n")
    return out
