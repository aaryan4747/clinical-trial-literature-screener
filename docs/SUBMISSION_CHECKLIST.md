# Pre-Submission & Interviewer Checklist

## 1. Deliverables Checklist
- [x] **Codebase (`clinical-trial-screener-v2`):** 4 specialized agents + LangGraph orchestrator + local FAISS RAG + live PubMed client + Gmail OAuth sender + CLI & Streamlit UI.
- [x] **Versioned Prompts:** [src/agents/prompts.py](file:///Users/aaryankarthik/Desktop/clinical-trial-screener-v2/src/agents/prompts.py) (`PROMPT_VERSION = "v1.0"`).
- [x] **Config Template Without Secrets:** [.env.example](file:///Users/aaryankarthik/Desktop/clinical-trial-screener-v2/.env.example).
- [x] **README.md:** Setup, architecture, screening rules, design rationale, limitations, and improvements after testing.
- [x] **Cited Sample Answers (Q1, Q2, Q3):** `docs/SAMPLE_ANSWERS.md`.
- [x] **Evaluation Table & 18 Passing Tests:** `docs/EVALUATION_REPORT.md` (`.venv/bin/pytest -v`).
- [x] **Exported LangSmith Traces (Normal, Retry/Failover, Approved & Rejected):** `docs/LANGSMITH_TRACES_EXPORT.md`.
- [x] **5–10 Min Walkthrough Script & AI Disclosure:** `docs/WALKTHROUGH_SCRIPT.md`.
- [x] **5 Streamlit UI Screenshots in `docs/screenshots/`:** (`01`–`05` captured).
- [ ] **Optional Visual PNGs to Drop into `docs/screenshots/`:**
  - [ ] `06_langsmith_normal_run.png` (from your open LangSmith tab)
  - [ ] `07_langsmith_retry_or_rejection.png` (from your open LangSmith tab)
  - [ ] `08_gmail_delivered_email.png` (from your Gmail inbox)

---

## 2. Secret-Safety Check (Run Before Zipping or Pushing to Git)

```bash
cd ~/Desktop/clinical-trial-screener-v2
grep -rnE "AIza|AQ\.|lsv2_|ya29\." src/ tests/ docs/ app_cli.py app_streamlit.py README.md .env.example
```
*(Expected output: **no matches / exit code 1**.)*

---

## 3. Create Clean Submission ZIP (Auto-Excludes Secrets & `.venv`)

```bash
cd ~/Desktop
zip -r clinical-trial-screener-submission.zip clinical-trial-screener-v2 \
  -x "clinical-trial-screener-v2/.env" \
  -x "clinical-trial-screener-v2/secrets/*" \
  -x "clinical-trial-screener-v2/.venv/*" \
  -x "clinical-trial-screener-v2/.vscode/*" \
  -x "clinical-trial-screener-v2/.pytest_cache/*" \
  -x "clinical-trial-screener-v2/**/__pycache__/*" \
  -x "clinical-trial-screener-v2/data/delivery_ledger.json" \
  -x "clinical-trial-screener-v2/.DS_Store"
```

Verify the ZIP contains **zero** secrets:
```bash
unzip -l ~/Desktop/clinical-trial-screener-submission.zip | grep -E "\.env$|secrets/|token\.json|credentials\.json|\.venv/"
```
*(Expected output: **empty**.)*
