# Sundai Hack 152: three cases, one day

At Sundai Hack 152 (Harvard i-lab, December 6, 2026), people who share their own medical data for research brought their cases to a room of engineers, physicians and scientists, working with Harvard Medical School researcher [Mahdi Moqri](https://moqri-lab.org) and the nonprofit Research to the People. This repository holds what we built for each case.

**Live site:** https://wilsonwu-ai.github.io/sundai-hack-152/ . The code is open source (MIT). Results derived from Dan's and John's data stay private. The only patient data published is a de-identified excerpt of the case 3 result lines and timeline, which her family shared for the Second Look demo.

| Case | What we built | Page | Code |
| --- | --- | --- | --- |
| Dan · brain tumor | **MixCheck**: tests which of two immune-cell estimates of his tumor its own data supports | [MixCheck](https://wilsonwu-ai.github.io/sundai-hack-152/mixcheck.html) | `mixcheck/` |
| John · undiagnosed | **A per-copy genome check** of the 2019 hackathon's candidate genes against today's ClinVar, also contributed to [AIdoGood/john](https://github.com/AIdoGood/john/pull/3) | [John's genome check](https://wilsonwu-ai.github.io/sundai-hack-152/john.html) | `scripts/john_check.py` |
| Case 3 · a fellow hacker's mother | **Second Look**, an AI tumor board for families: drop in scanned reports and see what was tested, what was never tested, whether any gene can be targeted, and cited questions for the next visit. Built by the team that formed around case 3. | [Second Look](https://wilsonwu-ai.github.io/sundai-hack-152/second-look/) | `docs/second-look/`, `scripts/second_look_evidence.py` |
| Case 3 · the same case | **Glioblastoma review prep**: a cited guide for the family's next oncology review, and a clinical-trial finder. The family's personal brief stays private. | [The research](https://wilsonwu-ai.github.io/sundai-hack-152/gbm-review.html) | `scripts/trial_finder.py` |
| For doctors · the same case | **Second Look MD**, a doctor portal: a checklist of what is on file, a one-page answer first, a decision tree of what-ifs, and a history you can go back in | [Second Look MD](https://wilsonwu-ai.github.io/sundai-hack-152/md/) | `docs/md/`, `scripts/consensus_cli.py` |

## How we worked

- **Synthetic first.** Each tool was tested on made-up data with a known answer before it touched patient data.
- **Patient data stays local.** Real files are read offline on one machine, and results go to each case's team privately. The one exception is the Second Look demo, which uses a de-identified excerpt that her family shared for it.
- **Every claim sourced.** Numbers on the pages link to their papers, guidelines or registries.
- **Real data breaks things.** The first real files exposed two input bugs, a log-scaled column read as linear and spreadsheet-formatted numbers dropped. Both were fixed and covered by tests before any result was read.

## MRI import and review summary

`scripts/mri_pipeline.py` is a minimal, conservative importer for the case 3 MRI review workflow. It accepts local DICOM/NIfTI files and radiology reports, or a Google Drive file/folder ID with a short-lived OAuth access token. It writes `summary.json` and a browser-openable `summary.html`; it does not diagnose from image pixels or send raw scans to a language model.

Install optional imaging support and run locally:

```bash
pip install -e '.[imaging]'
python scripts/mri_pipeline.py --input /path/to/study /path/to/report.pdf --out out/mri-review
open out/mri-review/summary.html
```

For a Drive selection, the token must have read access to the selected file/folder:

```bash
GOOGLE_DRIVE_ACCESS_TOKEN='...' \
python scripts/mri_pipeline.py --drive-id DRIVE_FILE_OR_FOLDER_ID --out out/mri-review
```

The output contains DICOM metadata (with patient fields omitted), NIfTI dimensions/orientation/voxel sizes, report excerpts, import errors, and explicit clinical limitations. A production deployment should put this command behind an authenticated job worker, encrypted temporary storage, retention/deletion controls, and a clinician review step.

### Browser upload and background jobs

The **Scans** tab on `docs/second-look/` submits selected files to `scripts/mri_server.py`, polls the job in the background, and reveals an **Open MRI summary report** link when processing finishes. Start the minimal service from the repository root:

```bash
pip install -e '.[imaging,web]'
python3 scripts/mri_server.py
```

Then open `http://127.0.0.1:8000/second-look/`. For a cloud deployment, this repository includes `Dockerfile` and `render.yaml`:

1. Create a Render Web Service from this repository using the included Blueprint.
2. Wait for `/health` to return `{"status":"ok"}` and copy the service URL.
3. In `docs/second-look/index.html`, uncomment the `window.MRI_API_URL` example near the bottom and replace it with `https://YOUR-SERVICE.onrender.com/api/mri`.
4. Commit and push that frontend change so GitHub Pages uses the backend.

The service is intentionally a small prototype: add authentication, HTTPS, encrypted storage, retention limits, and a durable queue/object store before using real patient scans.

---

## MixCheck: Dan's case

**How many immune cells are really in Dan's brain tumor?** His tumor's bulk RNA puts natural killer (NK) cells at 7.7% of its cells. Its single-cell RNA finds T and NK cells together at 0.3%. MixCheck un-blends the bulk RNA using the tumor's own single cells as the reference, with mRNA-content correction (an answer in cells, not RNA), bootstrap intervals, and two direct checks that do not depend on the fit.

**Page:** https://wilsonwu-ai.github.io/sundai-hack-152/mixcheck.html

![A 17-second loop. A tumor sample's cells blend into one bulk RNA reading. On a log scale, the bulk method's 7.7% and the single-cell count's 0.3% disagree. In a synthetic test with a true value of 0.3%, MixCheck's 95% range of 0 to 1.5% rules out 7.7%.](docs/img/mixcheck-loop.svg)

<sub>The MixCheck numbers in this loop come from a synthetic test with a known answer. Results from Dan's own data are not posted here.</sub>

### The idea in four pictures

![A tumor is a crowd of many kinds of cells: mostly tumor cells, some microglia (the brain's cleanup cells) and a few immune guards, the NK and T cells.](docs/img/idea-1-crowd.svg)

![Two ways of counting the guards disagree. Blend it all (bulk RNA): 7.7% NK cells. Count one by one (single-cell RNA): 0.3% T and NK cells together. 25 times apart.](docs/img/idea-2-two-counts.svg)

![MixCheck un-blends the smoothie with this tumor's own recipes: tumor, cleanup and guard recipe cards, each times an unknown amount, add up to the bulk RNA smoothie. The guard amount is the unknown we want.](docs/img/idea-3-unblend.svg)

![Two simple checks catch a wrong answer. Left: which cells make a guard gene, since tumor-made genes cannot count guards. Right, with example bars: the guard RNA needed if 7.7% were true against what the bulk holds; too little rules out 7.7%.](docs/img/idea-4-checks.svg)

### The story: situation, task, action, result

#### Situation: why Dan's question first

Dan and John share their own medical data for research; a third case joined on the day.

| | John | Dan (MixCheck) |
| --- | --- | --- |
| Condition | Ehlers-Danlos syndrome and possibly other undiagnosed conditions | Grade 4 IDH-mutant astrocytoma, a brain tumor, diagnosed in December 2023 |
| What he shares | Clinical and genomic data, including a near telomere-to-telomere genome: more than 7 TB | Tumor DNA and RNA, 60,575 single cells, serial liquid biopsies, vaccine immune monitoring, two-plus years of MRI |
| The open problem | A diagnosis | Seven questions his family posts at [openastrocytoma.com](https://openastrocytoma.com) |

**MixCheck takes Dan's family's question 07.** Bulk RNA puts NK cells at 7.7% of the tumor, but single-cell RNA finds T and NK cells together at 0.3%. Four reasons it came first:

1. **It can be settled in a day, and checked.** Two numbers from one tumor, more than 25-fold apart. A third, independent estimate with an honest range can say which one the data supports.
2. **The family named the method.** Their site says deconvolution against the sample's own single-cell reference could settle it. MixCheck is that method, built so anyone can rerun it.
3. **It feeds a question they care about.** Their question 03 asks why the tumor is immune-cold. NK cells at 7.7% and T plus NK cells at 0.3% tell opposite stories about a tumor treated with checkpoint immunotherapy and a personal vaccine.
4. **The data exists and fits on a laptop.** Bulk RNA and single-cell RNA from the same tumor are both in the shared data.

John's case is a search for a diagnosis across a whole genome, where every candidate gene needs clinical review before it means anything. It continues as an open volunteer project on [AIdoGood](https://aidogood.github.io/AIdoGood/project.html?id=undiagnosed-1), mentored by Mahdi Moqri; our contribution is the [genome check](#johns-genome-check) below.

#### Task: settle 7.7% against 0.3%

Estimate what share of the tumor's cells are NK (and T) cells from its bulk RNA, and say which published number the data supports. Done means:

- **An answer in cells, not RNA,** since the 0.3% is a count of cells.
- **A 95% range,** so a number can be ruled out rather than argued about.
- **Checks that do not trust the fit.**
- **Proof on synthetic data with a known answer** before any patient data.
- **Runs offline on a laptop,** with no patient data in this repository.

#### Action: what we built, and why this method

![How MixCheck works: single-cell RNA from the same tumor becomes reference profiles; the bulk RNA is un-blended against them, turned into cell shares with a 95% range and written to a one-page report; two checks read the raw bulk and the reference and never use the fit.](docs/img/method.svg)

1. **Use the tumor's own cells as the reference.** Bulk deconvolution compares the blend with reference profiles of each cell type, often built from other people's blood cells. In a brain tumor, a gene that a generic panel treats as an NK marker may be made by tumor cells or microglia, which would inflate the NK estimate. Profiles built from this tumor's own single cells remove that mismatch.
2. **Fit the blend robustly.** Non-negative least squares (no cell type below zero), weighted so the most abundant genes do not dominate, with Huber weights and trimming so genes that bulk and single-cell platforms measure differently cannot drag the fit. The trimming threshold is loose on purpose (tau = 3, genes more than about 8-fold off the fit): in a synthetic power check, a strict threshold deleted the rare type's own marker genes and turned a true 0.3% into as much as 7.9%.
3. **Convert RNA shares into cell shares.** A large cell puts more RNA into the blend than a small one. Dividing by each type's RNA per cell, measured in the single-cell data, gives shares of cells, the unit of the 0.3% count.
4. **Put a range on it.** Resampling genes 500 times gives a 95% interval. A range can rule a number out; a point estimate only adds a third opinion.
5. **Check without trusting the fit.** First, which cells make each "NK" marker gene in this tumor: a gene made mostly by tumor cells cannot count NK cells. Second, would 7.7% leave a trace: compare the bulk RNA at NK marker genes with what 7.7% would predict. A ratio far below 1 rules the claim out.
6. **Prove it on synthetic data first.** Tests with fixed seeds, a power check over 16 synthetic worlds, and a stability line in every report: the estimate across trimming settings, and how many of the target's own marker genes the fit kept.

**Why not simply trust the single-cell count?** Taking tissue apart into single cells can lose fragile cells, so single-cell counts can undercount immune cells. MixCheck treats 0.3% as a claim to test, the same as 7.7%.

#### Result

**On synthetic data, where the answer is known (0.3%), with a 7.7% claim:**

- MixCheck estimates **0% of cells (95% range 0 to 1.5%)**, so it rules out 7.7%.
- At the NK marker genes, the bulk holds about **0.17** of the RNA that 7.7% would need, against 1.15 for MixCheck's estimate and 0.95 for the single-cell count (1 means a fit).
- Across 16 synthetic worlds and three noise conditions, the default's 95% range excluded the wrong answer in every run, whether the truth was 0.3% or 7.7%. The ranges held the truth 81 to 94% of the time, so read them as roughly 90%. Full table in `docs/METHOD.md`.

![SYNTHETIC demo: the estimate and its 95% interval sit near the single-cell count, far below the 7.7% claim](docs/demo-SYNTHETIC.png)

Full synthetic report, the page every run writes: https://wilsonwu-ai.github.io/sundai-hack-152/report.html

**On Dan's data:** run at the event, after two input-reading bugs the real files exposed were fixed and covered by tests (a log-scaled column read as linear, and spreadsheet-formatted numbers dropped). Results derived from patient data stay out of this repository under the event's data rules; they are shown live at the demo.

### Install and run MixCheck

Python 3.11 or newer with numpy, scipy, pandas, h5py, openpyxl and matplotlib. No network access is needed.

```
python -m mixcheck demo --out out/demo-SYNTHETIC
```

`demo` runs the whole pipeline on a synthetic world. Every title and file says SYNTHETIC. It writes `results.json`, `summary.md`, `figure.png`, `figure.svg` and `report.html`.

Every run also writes `report.html`: one self-contained page (no scripts, nothing loaded from the network) with the headline, the stability check, the figure, the claim check and which cells make the listed genes. Open it in any browser. Live synthetic example: https://wilsonwu-ai.github.io/sundai-hack-152/report.html

```
python -m mixcheck run \
  --bulk data/bulk.csv --bulk-name "Lab A" \
  --sc data/filtered_feature_bc_matrix.h5 --labels data/cell_labels.csv \
  --target "TARGET_LABEL" --claim "TARGET_LABEL=PERCENT" \
  --out out/run-001
```

`run` deconvolves one bulk sample. `--claim LABEL=PERCENT` may repeat. If LABEL is a cell type it is a claim about that type; otherwise it is a named source claiming a fraction of the target. The target is never merged into "Other", however few cells it has. A run refuses to write into an existing directory, so a scored run is never overwritten. The bulk values must be linear (TPM, FPKM or counts); `--value-col` picks the column, and the load report gives its total.

The summary also says how stable the target's estimate is: its value across trimming settings, and how many of the target's own marker genes the fit kept. When the fit trims away more than a fifth of them, the summary warns that the estimate may be confirming itself (see "Why the default threshold is loose" in `docs/METHOD.md`).

```
python -m mixcheck selfcheck --sc data/filtered_feature_bc_matrix.h5 \
  --labels data/cell_labels.csv --spike-type "TARGET_LABEL" --out out/selfcheck-001
```

`selfcheck` builds the reference from half of the single-cell data, makes pseudo-bulks from the other half at known compositions (spiking one type from 0.1% up to 7.7%), and shows estimate versus truth.

Run `python -m mixcheck run --help` for every option. The method is in `docs/METHOD.md`.

---

## John's genome check

**Page:** https://wilsonwu-ai.github.io/sundai-hack-152/john.html . Also contributed to John's project as [AIdoGood/john#3](https://github.com/AIdoGood/john/pull/3).

`scripts/john_check.py` re-tests named genes (built for the 2019 candidates TNXB, ALDOB and TTN) one copy at a time in a phased genome assembly: consequences on each copy from the bcftools/csq annotation, the assembly's confident regions, ClinVar's classification for the exact allele from a local ClinVar file, structural variants from the assembly and two read-based callsets, and, for TNXB, the RCCX region where a deletion can fuse TNXB with TNXA. It gives a verdict on both copies per gene. Offline, standard library only.

```
python -I scripts/fetch_genes.py ALDOB TTN TNXB CYP21A2 C4A C4B TNXA CYP21A1P --out data/annotation/genes.json
python -I scripts/john_check.py --csq john.csq.vcf.gz --bed john.dip.bed --sv-assembly john.sv50.vcf.gz \
    --sv-reads hifi=hifi.sniffles.vcf.gz --sv-reads ont=ont.sniffles.vcf.gz --clinvar clinvar.vcf.gz \
    --annotation data/annotation/genes.json --genes ALDOB,TTN,TNXB --out out/john-check-1
```

`fetch_genes.py` sends only gene symbols to Ensembl. Results derived from John's genome go to his case team through Research to the People; none are posted.

---

## Case 3: Second Look

**An AI tumor board for families who do not have one.** Live: https://wilsonwu-ai.github.io/sundai-hack-152/second-look/ . No doctor reviews its results: they are questions to bring to the care team.

![A loop: scanned report pages slide into a checklist, the untested rows pulse, and a quote-checked seal stamps an answer card.](docs/second-look/img/sl-loop.svg)

| | |
| --- | --- |
| ![Six scanned report pages from two labs, skewed and stamped.](docs/second-look/img/sl-pic-1-pile.svg) | ![A checklist: five markers with results, five rows marked not tested.](docs/second-look/img/sl-pic-2-blanks.svg) |
| A family holds a pile of scanned reports. | The reader lists what was tested, and the blanks. |
| ![An answer card joined to its source quote, with a quote-checked seal.](docs/second-look/img/sl-pic-3-checked.svg) | ![A patient hands a printed question sheet to a doctor across a desk.](docs/second-look/img/sl-pic-4-questions.svg) |
| Every answer is tied to a quote that code checked. | The family walks in with the right questions. |

### Situation

Glioblastoma is the most common malignant primary brain tumor in adults, and most families meet it with a pile of scanned reports. Case 3 is a fellow hacker's mother: six reports from two labs, a tumor in the parietal lobe, radiation and temozolomide under way, and an oncology review coming up. Her family found that pasting everything into one chat window produced long, generic answers a doctor would not act on. Unlike Dan's and John's, hers is the common case, so a tool that helps her can help many families.

### Task

1. Find any gene the tumor has switched on that a drug can target.
2. Decide whether immunotherapy is worth pursuing, and what it would take to know.
3. Make it general purpose: any family, any reports, no login, nothing uploaded, and realistic about what doctors will do and what costs money.

### Action

![Seven steps: read the reports, pull the markers, apply the WHO 2021 rules, match the cited evidence, an AI tumor board of five seats feeding one skeptic, code checks every quote, then plain answers and questions to bring.](docs/second-look/img/sl-pipeline.svg)

- **Code reads the reports.** PDF.js reads each page's text layer in the browser; pages that are only images go through Tesseract OCR. `extract.js` keeps the exact line behind every marker and flags reports that disagree. The form then holds what was read, so a misread value can be fixed.
- **Code applies the WHO 2021 rules** (`engine.js`). Each evidence row carries a condition on the patient's results and comes out as *applies*, *does not apply* or *needs a test*, and every undecided row names the test that would decide it. No model guesses the diagnosis.
- **Five research seats** (genomics, immunotherapy, treatment, living well, trials and access) each pulled evidence with exact quotes. `scripts/second_look_evidence.py` then fetched every source (PubMed, FDA, ClinicalTrials.gov) and checked every quote word for word. Two review agents read every claim against its source; each fix they proposed was checked against the source in code before it went in, and a skeptic seat names the weakest advice.
- **Every recommendation carries a realism tag:** standard care, worth asking, ask about cost, trial only, tested and did not help, or unproven.
- **The results read in order**, each step feeding the next: pathology (what was tested, what each test looks for, what it means), what was never tested, a drug target or a case for immunotherapy, treatment and timing, living well and fringe ideas, trials and access, then a plan for the visit with a printable question sheet.
- **Background for awareness**: what people notice first, why the tumor causes it (a brain diagram with five numbered effects) and how common it is, from 26 facts each matched word for word against its source (`docs/second-look/data/facts.json`). A test fails if the section shows a number that no checked quote backs.
- **Questions written from the reports**: the questions to bring quote the case's own values, tests and dates (`docs/second-look/asks.js`): the MGMT percentage and cut-off, which tests were run and which were not, when chemoradiation ends, what to settle before maintenance starts. A test fails if a question shows a number that neither the reports nor a cited, quote-checked row backs; with no timeline, a question falls back to general wording.

**How it is built.** The AI agents worked once, ahead of time; on every visit, code in the browser does the rest.

![How Second Look is built. Ahead of time, five AI seat agents wrote 63 findings, each with a quote; code fetched each source to check the quotes, two review agents checked each claim, and a skeptic agent named the weakest advice. On every visit, code in the browser reads the reports with 65 text rules and a rule engine picks the findings that apply, with no AI. Case 3, unchanged, also gets the agents' notes and the skeptic's view.](docs/second-look/img/sl-architecture.svg)

### Result

- **14 of 14** markers read correctly from her six full reports, with the one disagreement between reports (her age) flagged. That test runs only on one machine because the reports are private; the public tests use made-up reports.
- **63 of 63** evidence quotes found word for word in their sources, checked in code. The claim review then corrected rows that a quote check cannot catch, such as missing caveats and approval conditions.
- **14 test results** on file settled the diagnosis (glioblastoma, IDH-wildtype, CNS WHO grade 4, from the TERT promoter mutation) and the temozolomide question (MGMT methylated). Only one, a BRAF V600E stain, looked for a drug target.
- The answer to tasks 1 and 2 is **not yet**: the tests that would show a target or a biomarker were never run. A broad DNA and RNA panel and a mismatch-repair stain, both on tissue already stored, would show whether one exists. They may find nothing, and even a positive result may not change treatment now.

**Privacy.** The published case 3 is a de-identified excerpt of result lines and a month-level timeline, shared by her family for this demo. The reports themselves never enter this repository, and files a visitor reads on the page never leave their browser.

```
python -m pytest -q tests/test_second_look.py                                      # engine, reader and pathology run under node 18+
python scripts/second_look_evidence.py check docs/second-look/data/evidence.json   # re-fetches every source and re-checks every quote
```

### 3D view

[Open the brain illustration](https://wilsonwu-ai.github.io/sundai-hack-152/second-look/brain-3d.html) or open it beside the five effects in Second Look. Rotate the brain, look through the left hemisphere, and select a marker to explore the layers. An illustration, not a scan. The brain is an average adult brain template; the tumor's size and shape are made up.

To regenerate the standard SPZ assets, use Python 3.12 with numpy, scipy, nibabel, scikit-image and nilearn (nilearn ships the template's gray matter, white matter and T1 maps), then run from the repo root:

```sh
python scripts/brain3d/make_brain_splats.py
```

The seed defaults to 152. For a small run, add `--count 2000 --output /tmp/brain-splats`. Open `brain-3d.html?poster=1` for a fixed view without controls.

Brain template: MNI ICBM 152, McConnell Brain Imaging Centre ([license](docs/second-look/3d/NOTICE.txt)). Rendered as 3D Gaussian splats with Spark and three.js.

In “How the effects connect,” follow the arrows from the tumor through swelling and pressure to symptoms. Focus or tap a box to read the words behind it and see the sources. Selecting an effect also highlights it in the list and in the open brain view. The cascade adapts [patient-map-kit by Maya Levy](https://github.com/mayafrommiami/patient-map-kit), used under the MIT license.

## Case 3: glioblastoma review prep

**Page:** https://wilsonwu-ai.github.io/sundai-hack-152/gbm-review.html

A cited guide for families of adults with newly diagnosed IDH-wildtype glioblastoma: what the markers mean, what could be targetable, what the immunotherapy trials found, and the questions to bring to the review. It covers both MGMT results and holds no patient data; the family's personal brief stays private.

`scripts/trial_finder.py` pulls recruiting glioblastoma trials from ClinicalTrials.gov and quotes the eligibility lines on MGMT, IDH and timing, which the registry has no structured fields for. Its labels are a first filter; read each record and confirm with the treating team.

```
python -I scripts/trial_finder.py --setting newly-diagnosed --mgmt methylated --idh wildtype --out trials.md
python -I scripts/trial_finder.py --setting any --country India
```

## Second Look MD: a workspace for the treating team

**Page:** https://wilsonwu-ai.github.io/sundai-hack-152/md/

![Every file or what-if adds a version; going back never deletes one](docs/md/img/branches.svg)

The team asked for a portal doctors could work in, not only read. Second Look MD keeps the Second Look engine and adds four things:

- **A checklist of what is on file.** Twelve kinds of records (MRI, CT, PET, X-ray, pathology, molecular tests, surgery, radiation, chemotherapy or immunotherapy, clinic notes, medications, blood tests) tick as each file is read. Anything the case timeline mentions that nobody attached gets flagged.
- **The answer first.** Every version opens on a one-page answer: the bottom line, the symptoms and findings with their report lines, the things to consider, what the reports did not consider, and the questions for the next visit. The cited evidence sits under "Show the work".
- **A decision tree of versions.** Each new file or what-if ("What if MGMT is unmethylated?", "What if this is true progression?") adds a node that says what changed from the version before. Zoom, focus a branch, and keep going from any node.
- **Every claim one click from its source.** Click a finding read from a report, such as "IDH1 and IDH2: wildtype", and the report opens in a popup with that line highlighted. Each item under "Things to consider" links to its paper or guideline. The report text never leaves the browser.
- **A history you can go back in.** Every version is timestamped. Pick one, preview it read-only, then continue from it. Later versions stay in the tree, so nothing is ever lost.

Files are read in the browser, and the case is saved only in that browser. The one network call that carries words about the case is the optional literature search. After a click, it sends only the query shown on screen (for example "glioblastoma IDH-wildtype MGMT methylated") to Europe PMC and ClinicalTrials.gov. Decision support for clinicians, not a diagnosis.

### Consensus evidence and its command line

`scripts/consensus_cli.py` searches the Consensus paper index in medical mode, limited to human, peer-reviewed studies. The key comes from `CONSENSUS_API_KEY` or `~/.config/consensus/api_key` and never enters this repository. `docs/md/data/consensus.json` holds the results for nineteen generic questions behind the portal's branches. Eight came first: pseudoprogression, Tumor Treating Fields, proton radiation, recurrence, MGMT either way, hypermutation and BRAF V600E. Six more came from the team's review rehearsal: how to grade a tumor that looks lower grade but carries a TERT promoter mutation, temozolomide beyond six cycles, late MRI changes after protons, low lymphocyte counts during chemoradiation, regorafenib at recurrence (the GBM AGILE trial found no benefit) and the choice of antiseizure medicine. Five more cover IDH-mutant gliomas, so a case someone uploads that is not glioblastoma also gets sourced answers: what a CDKN2A/B homozygous deletion means for the grade, temozolomide after radiation for a grade 3 astrocytoma (CATNON, kept once although the search returned it three times), PCV chemotherapy for a 1p/19q-codeleted oligodendroglioma, vorasidenib for grade 2 (INDIGO) and the ASCO-SNO and ASTRO guidelines. Each was searched again through the API, so every paper comes from Consensus itself rather than a copied list. For each paper the file keeps the title, journal, year, DOI and Consensus's one-line takeaway, and every DOI in the IDH-mutant set was checked at doi.org. Up to six matching questions appear under "Show the work", the most specific first.

```
python -I scripts/consensus_cli.py search "tumor treating fields newly diagnosed glioblastoma" --n 5 --medical
python -I scripts/consensus_cli.py batch scripts/consensus_questions.json --out docs/md/data/consensus.json
```

OpenEvidence was the team's first choice, but its developer API has no self-serve sign-up (access is by request), so the portal uses Consensus.

The team's research agents, a virtual tumor board in Claude Code that searches the literature, trials and variant databases and checks every citation, live in [akg745/sundai_hack_diagnosis](https://github.com/akg745/sundai_hack_diagnosis).

---

## Tests

```
python -m pytest -q tests
```

Every test runs offline. MixCheck's tests use synthetic data generated in code with fixed seeds; the genome check and trial finder tests use made-up genes, alleles and trial records. `tests/test_second_look.py` runs Second Look's engine, reader and pathology code under node, the same files the page loads, and skips those tests if node is missing.

```
python scripts/power_check.py --out out/power-SYNTHETIC-1 --tau 3
```

The power check asks whether MixCheck's estimate tells a true 0.3% from a true 7.7% across 16 synthetic worlds and three levels of platform noise. At the default it did in every run (table in `docs/METHOD.md`).

The graphics in `docs/img/` are drawn by `scripts/make_visuals.py` (standard library only); a test checks that the committed files match it.

## Data

Put input files in `data/`. That directory is gitignored, as is `out/` apart from its placeholder. Patient data, and any result derived from it, never enter this repository, apart from the de-identified case 3 excerpt in `docs/second-look/data/case3.json` that her family shared for the demo. See `data/README.md` for the expected files.

## License

MIT. See `LICENSE`.
