# Cited Answers to Assignment Sample Questions

> **Disclaimer:** Synthetic records (`SYN001`–`SYN008`) are **fictional test fixtures**, not real medical evidence. Live PubMed results reflect public abstracts retrieved on **2026-12-10**. This prototype does not provide medical advice.

---

## Sample Question 1
> **"What do the eligible synthetic trials report about metformin and cardiovascular outcomes?"**

- **Run Mode:** `synthetic_only` | **Search Date:** `2026-12-10` | **Critic Verdict:** `PASS` (`0 / 2` revisions)
- **Screening Summary:** Out of 8 synthetic records retrieved via local FAISS RAG, **3 trials (`SYN001`, `SYN002`, `SYN008`) qualified as `INCLUDE`**. The remaining 5 (`SYN004`, `SYN005`, `SYN006`, `SYN007` = `EXCLUDE`; `SYN003` = `NEEDS_REVIEW`) were excluded from the synthesis.

### Plain-Language Synthesis (Included Synthetic Trials Only)
The three eligible synthetic randomized trials report **mixed findings** regarding metformin and cardiovascular outcomes:
- **`SYN001` (2019, N=240):** Reported fewer composite cardiovascular events with metformin than placebo (**12/120 vs. 20/120**).
- **`SYN002` (2022, N=320):** Reported more events with metformin than placebo (**24/160 vs. 16/160**).
- **`SYN008` (2020, N=160):** Reported a near-identical event count between metformin and placebo (**6/80 vs. 7/80**).

Confidence intervals and p-values are **absent** in all three abstracts, baseline cardiovascular risk and treatment adherence are not described, and the trials measure slightly different endpoints and follow-up durations (12 vs. 18 months). Consequently, outcomes are **not pooled**, and these fictional trials **do not establish proven cardiovascular benefit**.

### Cited Evidence Table (Synthetic Included Trials)

| Record ID | Year | Study Design | Sample Size | Comparison | Primary Outcome | Key Reported Finding | Limitations | Citation |
|---|---|---|---|---|---|---|---|---|
| `SYN001` | 2019 | Randomized, placebo-controlled trial | 240 (120 metformin / 120 placebo) | Metformin vs. Placebo (+ usual care) | Composite of CV death, MI, stroke at 18 months | **12/120** metformin vs. **20/120** placebo events | No CI or p-value; baseline CV risk and adherence not described | Synthetic fixture (`SYN001`, `pmid: null`) |
| `SYN002` | 2022 | Randomized, placebo-controlled trial | 320 (160 metformin / 160 placebo) | Metformin vs. Placebo (+ usual care) | CV death, MI, or stroke over 18 months | **24/160** metformin vs. **16/160** placebo events | No CI or p-value; baseline CV risk not described | Synthetic fixture (`SYN002`, `pmid: null`) |
| `SYN008` | 2020 | Randomized, placebo-controlled trial | 160 (80 metformin / 80 placebo) | Metformin vs. Placebo | MI or stroke at 12 months | **6/80** metformin vs. **7/80** placebo events | No CI or p-value; shorter 12-month follow-up | Synthetic fixture (`SYN008`, `pmid: null`) |

*(Note: Live PubMed Section B remained cleanly empty in this `synthetic_only` run.)*

---

## Sample Question 2
> **"Which synthetic studies qualify under the screening rules?"**

- **Run Mode:** `synthetic_only` | **Search Date:** `2026-12-10` | **Duration:** `28s` (`0` retries) | **Critic Verdict:** `PASS`

### Screening Decisions Across All 8 Synthetic Fixtures (`SYN001`–`SYN008`)

| Record ID | Year | Decision | Failed Rule / Missing Detail | Rationale | Verbatim Supporting Quote |
|---|---|---|---|---|---|
| `SYN001` | 2019 | **INCLUDE** | All criteria met | Human RCT, 2019 (`>= 2015`), N=240 (`> 50`), metformin & CV outcomes in adults with T2D | *"enrolled 240 adults aged 40 to 75 years with type 2 diabetes. Participants were randomized to metformin (120 participants) or placebo (120 participants)"* |
| `SYN002` | 2022 | **INCLUDE** | All criteria met | Human RCT, 2022 (`>= 2015`), N=320 (`> 50`), metformin & CV outcomes in adults with T2D | *"320 adults with type 2 diabetes were randomized equally to metformin or placebo"* |
| `SYN003` | 2021 | **NEEDS_REVIEW** | Total sample size (and event counts) missing | Human RCT from 2021 with no definite exclusion, but sample size is omitted so `N > 50` cannot be verified | *"does not state how many participants were randomized, the event counts, follow-up duration, confidence intervals or p values"* |
| `SYN004` | 2014 | **EXCLUDE** | Publication year before 2015 (`2014`) | Published in 2014, failing the `>= 2015` publication year rule | *"This synthetic randomized trial enrolled 180 adults with type 2 diabetes"* (`publication_year: 2014`) |
| `SYN005` | 2020 | **EXCLUDE** | Animal study (non-human mouse model) | Preclinical experiment in 80 mice with no human participants | *"randomly allocated 80 mice with experimentally induced diabetes to metformin or vehicle ... involved no human participants"* |
| `SYN006` | 2023 | **EXCLUDE** | Sample size `<= 50` (exactly 50 participants) | Enrolled exactly 50 adults; rule requires strictly greater than 50 (`N > 50`) | *"enrolled exactly 50 adults with type 2 diabetes: 25 were randomized to metformin and 25 to placebo"* |
| `SYN007` | 2024 | **EXCLUDE** | Non-randomised study (observational cohort) | Retrospective cohort where clinicians selected treatment; not randomized | *"retrospective cohort included 600 adults with type 2 diabetes ... participants were not randomized"* |
| `SYN008` | 2020 | **INCLUDE** | All criteria met | Human RCT, 2020 (`>= 2015`), N=160 (`> 50`), metformin & CV outcomes in adults with T2D | *"enrolled 160 adults with type 2 diabetes, with 80 randomized to each arm"* |

---

## Sample Question 3
> **"Which recent PubMed trials investigate metformin and cardiovascular outcomes in adults with type 2 diabetes?"**

- **Run Mode:** `pubmed_only` | **Search Date:** `2026-12-10` | **Duration:** `49s` | **Critic Verdict:** `PASS`
- **Definition of "Recent":** Published between **2021 and 2026** (last 5 years from search date `2026-12-10`, respecting the `>= 2015` rule).
- **PubMed E-utilities Query Used:**
  ```text
  (metformin[Title/Abstract]) AND ("type 2 diabetes mellitus"[MeSH Terms] OR "type 2 diabetes"[Title/Abstract]) AND ("cardiovascular diseases"[MeSH Terms] OR cardiovascular[Title/Abstract]) AND (randomized controlled trial[Publication Type] OR clinical trial[Publication Type])
  ```
- **Synthetic Section A:** Empty (`0` synthetic records queried; kept strictly separate from live PubMed Section B).

### Plain-Language Synthesis (Included Live PubMed Trials Only)
Out of **8 live PubMed articles** retrieved, **1 randomized controlled trial (`PMID:36129997`)** met all inclusion criteria for evaluating cardiovascular outcomes of add-on glucose-lowering medications in adults with type 2 diabetes already taking metformin. Across **5,047 participants** followed for a mean of **5.0 years** (GRADE trial), adding insulin glargine U-100, glimepiride, liraglutide, or sitagliptin to ongoing metformin yielded **no material differences** among treatment groups for major adverse cardiovascular events (MACE), heart failure hospitalizations, cardiovascular death, or all-cause death. For any cardiovascular disease outcome compared with the combined results of the other three groups, liraglutide had a lower hazard ratio (**0.7, 95% CI 0.6–0.9**); however, confidence limits were **not adjusted for multiple comparisons**.

### Included Live PubMed Evidence Table

| Record ID | Year | Title | Sample Size & Design | Comparison | Key Reported Findings | Limitations | PubMed URL |
|---|---|---|---|---|---|---|---|
| `PMID:36129997` | 2022 | *Glycemia Reduction in Type 2 Diabetes - Microvascular and Cardiovascular Outcomes.* | 5,047 adults with T2D (RCT) | Glargine U-100, glimepiride, liraglutide, or sitagliptin added to ongoing metformin | Over mean 5.0 years: MACE **1.0** per 100 person-years, HF hospitalization **0.4**, CV death **0.3**, all-cause death **0.6** (no significant group differences). HRs for any CVD vs. combined other arms: glargine **1.1** (95% CI 0.9–1.3), glimepiride **1.1** (0.9–1.4), liraglutide **0.7** (0.6–0.9), sitagliptin **1.2** (1.0–1.5). | Confidence limits for HRs were not adjusted for multiple comparisons. | https://pubmed.ncbi.nlm.nih.gov/36129997/ |

### Excluded Live PubMed Records (7 of 8)

| Record ID | Year | Decision | Failed Rule / Exclusion Rationale | PubMed URL |
|---|---|---|---|---|
| `PMID:34672967` | 2021 | **EXCLUDE** | Out of scope (intervention): investigates tirzepatide vs. insulin glargine rather than metformin-centric CV outcomes | https://pubmed.ncbi.nlm.nih.gov/34672967/ |
| `PMID:37929764` | 2023 | **EXCLUDE** | Out of scope (outcome): primary endpoint is cognitive decline rather than cardiovascular events | https://pubmed.ncbi.nlm.nih.gov/37929764/ |
| `PMID:36152639` | 2022 | **EXCLUDE** | Out of scope (intervention/outcome): investigates tirzepatide vs. insulin glargine focusing on kidney outcomes | https://pubmed.ncbi.nlm.nih.gov/36152639/ |
| `PMID:35917580` | 2022 | **EXCLUDE** | Out of scope (outcome): evaluates R-form verapamil added to metformin for glycemic control (HbA1c), not CV outcomes | https://pubmed.ncbi.nlm.nih.gov/35917580/ |
| `PMID:37742004` | 2023 | **EXCLUDE** | Out of scope (population/outcome): assesses left ventricular function (GLS) in patients without established CVD | https://pubmed.ncbi.nlm.nih.gov/37742004/ |
| `PMID:35789192` | 2022 | **EXCLUDE** | Non-primary RCT: post hoc analysis of a prior trial rather than a primary randomized controlled trial | https://pubmed.ncbi.nlm.nih.gov/35789192/ |
| `PMID:35351535` | 2022 | **EXCLUDE** | Out of scope (population): studies adolescents with type 1 diabetes rather than adults with type 2 diabetes | https://pubmed.ncbi.nlm.nih.gov/35351535/ |
