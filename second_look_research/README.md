# Second Look Research

A research workspace for one family: ask a question about the case, and one research agent plans an
investigation from the case facts, searches live sources, looks for evidence against as well as for, and returns a
cited report. Code checks every quote against the text the source actually returned, so a finding whose quote isn't
found in its source is removed rather than shown.

It runs on a local server: the page at `docs/second-look/research.html` is the front end, and the agent, the model
credential and the research notebook stay on the machine running the server.

```
python3 -m venv .venv && .venv/bin/pip install -r second_look_research/requirements.txt
export ANTHROPIC_API_KEY=...                    # or: ant auth login
.venv/bin/python -m second_look_research serve  # http://127.0.0.1:8765/second-look/research.html
```

Other commands: `python -m second_look_research context` prints exactly what is sent to the model;
`python -m second_look_research ask "question" --yes` runs one investigation in the terminal.
Tests (offline, scripted model): `python -m pytest -q tests/test_research.py`.

## Hosting it so the GitHub Pages link works

The page on GitHub Pages calls the hosted server named in `research.html` (`window.SLR_API_URL`). `render.yaml` defines
it as the `second-look-research` service. To deploy:

1. In Render, choose New > Blueprint and select this repository. Render reads `render.yaml`.
2. When asked, set `ANTHROPIC_API_KEY` (a key you can revoke, with a spend limit set in the Claude Console) and
   `SLR_ACCESS_CODE` (any passphrase; give it to whoever runs the demo).
3. Check the service URL. If it is not `https://second-look-research.onrender.com`, put the real one in
   `window.SLR_API_URL` in `docs/second-look/research.html`.

What protects the key: every API call except `/api/status` needs the access code, at most `SLR_MAX_RUNS_PER_DAY`
investigations run per UTC day (15 in `render.yaml`), only one runs at a time, and browsers may call the API only from
`SLR_ALLOWED_ORIGINS`. The server refuses to listen beyond 127.0.0.1 without an access code. On Render's free plan the
server sleeps after about 15 idle minutes (the first request then takes up to a minute) and its disk is not kept, so
the notebook, map and agenda start fresh after it sleeps or redeploys.

## How one investigation runs

1. **Case facts** (`context.py`). Built at run time from `docs/second-look/data/case3.json`. Each fact has an id, a
   status (confirmed, derived, reported, conflicting, unknown) and its provenance: the exact report line for a
   confirmed value. A value is confirmed only if its line is found in the case file, so nothing is remembered from
   elsewhere. A fixed list of things that are *not* established stays `unknown`: NF1 biallelic loss and germline
   status, pathway activity, tumor purity, genes outside the shared variant table, current disease status, trial
   eligibility.
2. **Plan**: a structured call that names the facts and unknowns that matter, the steps, and the contradictions to
   look for.
3. **Research**: a bounded tool loop (default 14 turns, 32 tool calls) over read-only tools that call the public
   APIs directly:

   | Tool | Source | What it returns |
   | --- | --- | --- |
   | `search_pubmed`, `get_pubmed_abstracts` | NCBI E-utilities | PMIDs, then full abstracts and publication types |
   | `search_europe_pmc` | Europe PMC REST | abstracts, with preprints flagged |
   | `search_trials`, `get_trial` | ClinicalTrials.gov API v2 | status, last update, eligibility text, sites, contacts |
   | `civic_evidence` | CIViC GraphQL | curated variant evidence (levels A to E) and the diseases it is in |
   | `open_targets_target` | Open Targets GraphQL | tractability and drugs acting on a target |

   Every record a tool returns is stored in the run's `SourceStore` under a citable id (`PMID:…`, `NCT…`,
   `CIVIC:EID…`, `OT:…`).
4. **Report**: a structured call over the whole research conversation, using the schema in `prompts.py`. Each finding
   has a title, a plain explanation, an evidence category (clinical, guideline, trial, preclinical, case report,
   review, hypothesis), a strength, quotes, relevance tied to case-fact ids, contradicting evidence, missing
   information and next steps. Each trial has per-criterion assessments and unresolved criteria.
5. **Code checks** (`verify.py`):
   - A quote must appear word for word, after normalizing, in the source text fetched during this run. The
     normalization is the same as in `scripts/second_look_evidence.py`.
   - Findings with no matching quote are removed and listed as removed.
   - A trial's status, last update date, sites and contacts are copied from the registry record. Each eligibility
     criterion must be quoted from the record's own text.
   - Case-fact ids the model made up are dropped.
   - A finding labelled clinical whose cited sources are not clinical studies by publication type gets a warning, and
     so does a finding supported only by preprints.
6. **Independent check**: a separate model call sees each surviving finding with only its quotes and marks it
   supported, overstated (shown with a warning) or unsupported (removed).

The model is `claude-opus-5-5` with adaptive thinking. The research loop runs at effort `medium` and the report at
`high`; `SLR_EFFORT` and `SLR_MAX_TOOL_CALLS` change them. Server-side refusal fallback is on. Each run reports its
token use and estimated cost.

## The workspace across investigations

The page has four tabs: Investigate, Evidence map, Research agenda and Appointment prep. Everything below lives in
the same local SQLite file as the notebook (`data/private/research_notebook.sqlite`, gitignored).

- **Evidence map** (`dossier.py`). Each finished investigation is added as nodes and edges: the run, its findings,
  the sources and trials behind them, her case facts each finding depends on, the genes, pathways and therapies a
  finding names, the links between them (for example NF1 loss, activates, RAS/MAPK signaling), open questions and
  questions for her team. Only content that passed the code checks gets this far. Runs saved before the map existed
  are added when the server starts.
- **Building on earlier work.** Each new investigation receives a digest of the map's verified findings, trials and
  open questions, and is told to build on them and say when new evidence contradicts one. Sources read before are
  marked, and findings resting on new sources get a "New" tag.
- **Reassessment.** Each finding records the value of every case fact it depends on. If a fact later changes (a new
  report, a note entered in the workspace), the map flags the finding and names the change.
- **Research agenda.** Seven starting directions come from her record. Each investigation suggests two to four more,
  and near-duplicates are merged. Each item is scored 1 to 5 on relevance to her, importance, evidence gap and
  usefulness with her team; the priority is a fixed weighting of those four scores (35/25/20/20). One click
  investigates an item.
- **Follow-ups.** Any finding, gene, pathway, therapy, trial or open question can be explored further: explain
  more simply, how it applies to her, find contradicting evidence, investigate the mechanism, find related trials,
  or deep research. The first two use a short `quick` run (5 turns, 8 tool calls); the others use a full one. The
  finding's own quotes go to the agent as the starting point, and the new run is linked to it on the map.
- **Appointment prep.** Questions for her team gathered from every investigation, saved findings and tracked trials,
  each with a checkbox, printed as one sheet.

Modes: `standard` (14 turns, 32 tool calls), `deep` (24, 60, effort high), `discover` (what is new since earlier
runs), `quick` (5, 8, effort low).

## Privacy

The rest of Second Look works only in the browser. This workspace sends data out, so it asks first:

- Nothing reaches the model provider until the user ticks consent for that investigation, and the server refuses a
  run without it. The page shows exactly what is sent, and so does `python -m second_look_research context`.
- What is sent: the de-identified case facts the family shared for the demo (markers, month-level timeline), the
  question, and any practical notes the user typed in.
- Search queries go to the public APIs. `check_query` refuses queries that look like dates, long numbers or e-mail
  addresses, and any term listed in `data/private/deny_terms.txt`.
- The server listens on 127.0.0.1 only. The notebook (runs, saved findings, notes) is
  `data/private/research_notebook.sqlite`, which is gitignored.
- Tool output is passed to the model marked as untrusted data, and the prompt tells it to ignore instructions inside
  that data.

## MCP

[BioMCP](https://github.com/genomoncology/biomcp) (`biomcp-python` 0.7.3) was installed and its MCP tools listed
and called over stdio: about 35 tools covering articles, trials, variants, genes, drugs, the NCI database and
openFDA. The agent calls the APIs directly instead, for three reasons:

- BioMCP returns markdown rather than structured records.
- On an NF1 query, its article search added a cBioPortal summary reading "0 mutations in 0 samples", which a model
  could take as evidence.
- The quote check needs the exact source text, keyed by a stable id.

The Open Targets MCP endpoint (`mcp.platform.opentargets.org/mcp`) is reachable; its GraphQL API is used here.
Adding an MCP server later only means another entry in `tools.TOOLS` that stores the records it returns.

## Limits

- Searches PubMed and Europe PMC abstracts, not full texts.
- No WHO ICTRP or CTRI search; trials come from ClinicalTrials.gov only.
- No DepMap or other cell-line data is used.
- It does not decide trial eligibility or recommend a treatment. Every result is a set of leads and questions for her
  treating team.
