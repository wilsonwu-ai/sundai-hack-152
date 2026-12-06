# Second Look: product requirements

## Problem
Families facing IDH-wildtype glioblastoma, the most common malignant primary brain tumor in adults, get scanned reports they cannot easily read. Many are older, far from a tumor board, and unaware of tests that were never done or trials they could ask about. A general chat window gives generic, overlong answers that a doctor will not act on. The gap is a clear, cited, realistic second look.

## Users
- A family member who handles the reports and the doctor visits.
- A patient who is older or not comfortable with medical language.
- Families in places with few specialists or no access to trials.
- Clinicians who receive the printed questions.

## Goals and non-goals
Goals
- Turn scanned reports into a plain profile of what was tested, what was not, and what each result means.
- Show cited options, each tagged for realism, with what the doctor may say.
- Work for any similar patient, with one real case as the demo.

Non-goals
- No diagnosis, prescribing or treatment plan.
- No storing or uploading of reports.
- No live trial eligibility matching.
- No price figures.

## Requirements (P0 and P1)
P0
1. The page loads the demo case in one click and fills every result card.
2. A scanned report can be read in the browser into a profile that the user can correct.
3. Results follow a fixed chain, each step feeding the next: pathology (what the tumor is), what was never tested, a drug target or a case for immunotherapy, treatment and timing, living well and fringe ideas, trials and access, and the plan for the next visit.
4. Pathology lists tests done, what each looked for, a plain meaning, and tests not done as dashed "not tested" slots.
5. WHO 2021 rules are applied by code: in an IDH-wildtype diffuse astrocytic glioma, grade 3 tissue with a TERT promoter mutation reads as grade 4.
6. Genomics names the genes tested and those not tested, and which missing test would settle which decision.
7. Targets and immunotherapy states what can be judged now and what stays undecided until a named test.
8. Every recommendation carries one tag (standard care, worth asking, ask about cost, trial only, tested and did not help, or unproven), and the top asks carry a "what the doctor may say" line with a fair answer.
9. Time-sensitive questions are marked "Soon", and the plan for the visit puts the three most useful asks first.
10. Five specialist seats and one skeptic produce notes; disagreement is shown, not hidden.
11. Every cited claim has a quote that code checks against its source; unmatched quotes are dropped and never shown as checked.
12. The Questions to bring card prints on its own, with checkboxes.
13. Reports never leave the browser; a plain privacy statement is visible.
14. "Research aid, not medical advice; the treating team decides" is visible on results and on the printed sheet.
15. A hub page links to three case pages; the demo case is marked as the live demo.
16. A diagram shows the pipeline, the five seats, the skeptic and the code-check gate.

P1
17. A larger-text toggle that persists.
18. Fringe ideas appear with their best clinical evidence, and lab-only evidence is labelled as such.
19. Exercise and supportive care evidence appears under Living well.
20. A second, different test profile runs through the rules without code changes.
21. A short motion loop with a pause button and a still frame for reduced motion.
22. Costly items are tagged "ask about cost" without any figure unless sourced.

## How it works
1. Reader: scanned PDFs or pasted text become structured fields in the browser. The form then holds what was read, so the user can fix any value and run it again.
2. Rule engine: a fixed rule language reads the profile. Unknown fields mark a row "undecided until" the test that would decide it.
3. Evidence table: rows from deep research, each with grade, claim, source and an exact quote.
4. Five seats, run as separate agents: genomics, immunotherapy, treatment, supportive care, trials and access. Splitting the work avoids the muddle a single chat window produces.
5. Skeptic: challenges each seat and flags weak or conflicting evidence.
6. Code check: a script fetches each source and confirms the quote appears; failures are removed.
7. Output: the seven-step chain, then the printable question sheet.

## Risks and safeguards
- Not medical advice: banner on every result and print sheet; wording is "ask about", never "you should".
- Privacy: browser-only processing, no accounts, no uploads. Demo data is de-identified and shared by the family.
- Quote checking: code, not another model, confirms quotes; the seal appears only on a match.
- Realism tags: each item says whether it is standard care or something few can get, and what the doctor may say.
- AI failure modes: invented citations (blocked by the code check), generic or overlong answers (seats split by task, results ranked), false confidence (grades shown, thin data stated), misread scans (user correction step), over-hope about fringe or gene-level ideas (graded rows, lab-only labelled).
- Accessibility: status never by color alone, contrast checked by formula, plain words.

## Success measures
- Every displayed claim has a quote that passed the code check.
- A family member can find the tests not done and the questions to bring without help.
- The demo case and a second profile both run end to end.
- A clinician reading the printed sheet judges the questions reasonable to discuss.
- No unsourced numbers, names or places appear in the public repo.
