// Second Look research workspace. Talks only to the local server (same origin). Every string from the server or the
// model is text: it goes through esc() or textContent, never straight into HTML.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const link = (url, text) => (/^https:\/\//.test(url || "") ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(text)}</a>` : esc(text));

const SUGGEST = [
  "What research is relevant to her two NF1 truncating variants in an adult IDH-wildtype glioblastoma, and what does it not tell us?",
  "What evidence supports or contradicts immunotherapy for her profile: MGMT methylated, low tumor mutation burden, microsatellite stable, NF1 altered?",
  "Which clinical trials are worth investigating for her after radiation with temozolomide, and which criteria are still unresolved?",
  "What additional molecular information would most help evaluate therapeutic opportunities for her, and why?",
  "Which researchers or clinical programs specialize in NF1-altered or IDH-wildtype glioblastoma in adults?",
];
const PHASES = [["plan", "Plan"], ["research", "Search live sources"], ["report", "Write the report"], ["verify", "Check every quote"], ["support", "Independent check"]];
const CAT = { clinical_evidence: "Clinical evidence", investigational_human: "Early studies in people", guideline_or_standard: "Guideline or standard", clinical_trial: "Clinical trial",
  preclinical: "Preclinical (lab or animal)", case_report: "Case report", expert_review: "Expert review", hypothesis: "Hypothesis, untested" };
const STRENGTH = { strong: "Strong evidence", moderate: "Moderate evidence", limited: "Limited evidence", very_limited: "Very limited evidence" };
const REL = { direct: "Directly relevant", indirect: "Indirectly relevant", speculative: "Speculative relevance" };
const ASS = { appears_met: "Appears met", appears_not_met: "Appears not met", unknown: "Unknown" };
const CALL = { worth_asking_about: "Worth asking her team about", probably_not_a_fit: "Probably not a fit", unclear: "Unclear" };
const STATUS_ORDER = ["confirmed", "derived", "conflicting", "reported", "unknown"];
const STATUS_NAME = { confirmed: "Confirmed in a report", derived: "Derived by a rule", conflicting: "Conflicting", reported: "Reported, not from a report", unknown: "Unknown" };

let facts = {}, server = null, running = false, current = null, graph = { nodes: [], edges: [] }, byId = {}, agendaItems = [], savedItems = [];
const FOLLOW = [["simpler", "Explain more simply"], ["apply", "How does this apply to her?"], ["contradict", "Find contradicting evidence"],
  ["mechanism", "Investigate the mechanism"], ["trials", "Find related trials"], ["deeper", "Deep research on this"]];
const NODE_GROUPS = [["finding", "Findings"], ["entity", "Genes, pathways, therapies and concepts"], ["trial", "Trials"],
  ["question", "Open questions"], ["clinician_question", "Questions for her team"], ["fact", "Her case facts in use"],
  ["source", "Sources"], ["run", "Investigations"]];
const RELNAME = { produced: "produced", supported_by: "supported by", contradicted_by: "contradicted by", depends_on: "depends on her fact",
  about: "is about", found_trial: "found trial", raised: "raised", concerns: "concerns her fact", follows_up: "follows up on" };

// On GitHub Pages the page talks to the hosted research server named in research.html; served by a research server
// itself (local or hosted), it talks to that same server.
const API = location.hostname.endsWith("github.io") ? String(window.SLR_API_URL || "").replace(/\/$/, "") : "";
let code = sessionStorage.getItem("slr-code") || "";
const hdrs = (h = {}) => (code ? { ...h, "x-access-code": code } : h);

async function api(path, opts = {}) {
  const r = await fetch(API + path, { ...opts, headers: hdrs(opts.headers) });
  if (r.status === 401) { code = ""; sessionStorage.removeItem("slr-code"); renderUnlock("Enter the access code to continue."); }
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch {} throw new Error(m); }
  return r.json();
}
async function loadAll() {
  await Promise.all([loadContext(), loadSettings(), loadHistory(), loadSaved(), loadMap(), loadAgenda()]).catch(() => {});
}
function renderUnlock(msg = "") {
  $("#unlock")?.remove();
  $("#status").insertAdjacentHTML("beforeend", `<form id="unlock" class="r-unlock"><label for="code">Access code for this research server</label>
    <div><input id="code" type="password" autocomplete="off" required> <button class="btn small" type="submit">Unlock</button></div>
    <p class="mini muted" id="unlock-msg">${esc(msg || "Ask the person running this demo for the code.")}</p></form>`);
  $("#unlock").addEventListener("submit", async (e) => {
    e.preventDefault();
    code = $("#code").value.trim();
    try { await api("/api/context"); sessionStorage.setItem("slr-code", code); $("#unlock").remove(); await loadAll(); refreshRun(); }
    catch (err) { $("#unlock-msg").textContent = err.message; }
  });
}

// ---------- tabs ----------
function showTab(name) {
  document.querySelectorAll(".r-tabs button").forEach((b) => b.setAttribute("aria-current", b.dataset.tab === name ? "page" : "false"));
  document.querySelectorAll(".r-tab").forEach((t) => (t.hidden = t.id !== `tab-${name}`));
  if (name === "map") loadMap();
  if (name === "agenda") loadAgenda();
  if (name === "appointment") renderAppointment();
  history.replaceState(null, "", `#${name}`);
}
document.querySelector(".r-tabs").addEventListener("click", (e) => { const b = e.target.closest("[data-tab]"); if (b) showTab(b.dataset.tab); });

function needConsent() {
  if ($("#consent").checked) return false;
  $("#bar").scrollIntoView({ block: "start" }); $("#consent").focus();
  $("#consent").closest(".r-consent").classList.add("flash");
  setTimeout(() => $("#consent").closest(".r-consent").classList.remove("flash"), 1600);
  return true;
}
function followHtml(nodeId) {
  return `<div class="r-follow" role="group" aria-label="Ask about this">${FOLLOW.map(([a, l]) => `<button class="btn small ghost" type="button" data-follow="${esc(a)}" data-node="${esc(nodeId)}">${esc(l)}</button>`).join("")}</div>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-follow]"); if (!b || running) return;
  if (needConsent()) return;
  const label = byId[b.dataset.node]?.label || b.closest("article")?.querySelector("h3")?.textContent || "";
  showTab("investigate");
  $("#q").value = `${b.textContent}: ${label}`;
  investigate({ followup: { node_id: b.dataset.node, action: b.dataset.follow } });
});

// ---------- status, context, notes ----------
async function loadStatus() {
  const el = $("#status");
  if (API) el.innerHTML = `<p><span class="dot"></span><strong>Connecting to the research server&hellip;</strong></p><p class="mini muted">It sleeps when nobody is using it and can take up to a minute to wake.</p>`;
  try { server = await api("/api/status"); } catch { server = null; }
  if (!server) {
    el.innerHTML = API
      ? `<p><span class="dot bad"></span><strong>The research server is not answering</strong></p><p class="mini muted">It may still be waking up. Reload this page in a minute.</p>`
      : `<p><span class="dot bad"></span><strong>Local server not running</strong></p><p class="mini muted">This page needs the research server on this machine.</p>`;
    $("#offline").hidden = !!API; $("#ask").hidden = true;
    return;
  }
  el.innerHTML = `<p><span class="dot ${server.credentials ? "ok" : "bad"}"></span><strong>${server.credentials ? "Research server ready" : "No model credential"}</strong></p>
    <p class="mini muted">Model ${esc(server.model)}</p>
    <p class="mini muted">Live sources: ${server.sources.map(esc).join(", ")}</p>
    ${server.runs_left_today != null ? `<p class="mini muted">Investigations left today on this server: ${esc(server.runs_left_today)}</p>` : ""}`;
  if (server.access_code && !code) renderUnlock();
  if (!server.credentials) $("#run-note").textContent = "Set ANTHROPIC_API_KEY (or run `ant auth login`) where the server runs, then restart it.";
  refreshRun();
}

async function loadContext() {
  const ctx = await api("/api/context");
  facts = Object.fromEntries(ctx.facts.map((f) => [f.id, f]));
  $("#ctx-sum").textContent = `${ctx.summary} ${ctx.consent}`;
  const count = (s) => ctx.facts.filter((f) => f.status === s).length;
  $("#ctx-legend").innerHTML = STATUS_ORDER.map((s) => `<span class="st ${s}">${esc(STATUS_NAME[s])}: ${count(s)}</span>`).join("");
  const groups = { "Tumor and markers": (f) => f.source?.line || f.status === "derived",
    "Not established": (f) => f.status === "unknown" || f.status === "conflicting",
    "Timeline and notes": (f) => f.status === "reported" };
  const used = new Set();
  $("#ctx-groups").innerHTML = Object.entries(groups).map(([name, test], i) => {
    const list = ctx.facts.filter((f) => !used.has(f.id) && test(f));
    list.forEach((f) => used.add(f.id));
    return `<details ${i < 2 ? "open" : ""}><summary>${esc(name)} (${list.length})</summary><ul class="r-facts">${list.map(factLi).join("")}</ul></details>`;
  }).join("");
  $("#ctx-text").textContent = ctx.model_text;
}

const factLi = (f) => `<li><span class="st ${esc(f.status)}">${esc(f.status)}</span> <span class="lab">${esc(f.label)}</span>${f.value ? `: ${esc(f.value)}` : ""}
  ${f.source?.line ? `<span class="src">${esc(f.source.report)}: &ldquo;${esc(f.source.line)}&rdquo;</span>` : f.note ? `<span class="src">${esc(f.note)}</span>` : ""}</li>`;

async function loadSettings() {
  const s = await api("/api/settings");
  for (const [k, v] of Object.entries(s)) { const i = $(`#notes [name=${k}]`); if (i) i.value = v; }
}

$("#notes").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = Object.fromEntries(new FormData(e.target).entries());
  try { await api("/api/settings", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    $("#notes-msg").textContent = "Saved."; loadContext(); }
  catch (err) { $("#notes-msg").textContent = err.message; }
});

// ---------- asking ----------
$("#suggest").innerHTML = SUGGEST.map((s, i) => `<button type="button" data-i="${i}" aria-pressed="false">${esc(s)}</button>`).join("");
$("#suggest").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  $("#q").value = SUGGEST[+b.dataset.i];
  document.querySelectorAll("#suggest button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  refreshRun();
});
$("#q").addEventListener("input", refreshRun);
$("#consent").addEventListener("change", refreshRun);
$("#show-sent").addEventListener("click", () => { $("#sent").open = true; });
function refreshRun() {
  const ready = server?.credentials && !running && $("#consent").checked;
  $("#run").disabled = !(ready && $("#q").value.trim().length >= 8);
  $("#discover").disabled = !ready;
  if (server?.credentials && !running) $("#run-note").textContent = $("#consent").checked ? "" : "Tick the consent box to start.";
}
$("#run").addEventListener("click", () => investigate({ mode: document.querySelector("[name=mode]:checked").value, question: $("#q").value.trim() }));
$("#discover").addEventListener("click", () => investigate({ mode: "discover" }));

const QUICK = new Set(["simpler", "apply"]);
async function investigate(req) {
  if (running) return;
  running = true; refreshRun();
  const mode = req.followup ? (QUICK.has(req.followup.action) ? "quick" : req.followup.action === "deeper" ? "deep" : "standard") : req.mode || "standard";
  $("#run-note").textContent = mode === "deep" ? "Deep research: usually 5 to 10 minutes. Keep this tab open."
    : mode === "quick" ? "A short answer: usually under a minute." : "Usually 2 to 5 minutes. Keep this tab open.";
  $("#progress").hidden = false; $("#results").hidden = true; $("#feed").innerHTML = ""; $("#plan").innerHTML = "";
  setPhase(null);
  $("#progress").scrollIntoView({ behavior: "smooth", block: "start" });
  try {
    const r = await fetch(API + "/api/research", { method: "POST", headers: hdrs({ "content-type": "application/json" }),
      body: JSON.stringify({ ...req, question: req.question || "", consent: { send_case_facts: true, at: new Date().toString() } }) });
    if (r.status === 401) { code = ""; sessionStorage.removeItem("slr-code"); renderUnlock("Enter the access code to continue."); }
    if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail; } catch {} throw new Error(m); }
    const reader = r.body.getReader(), dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
        if (chunk.startsWith("data: ")) onEvent(JSON.parse(chunk.slice(6)));
      }
    }
  } catch (err) {
    feed(`<span class="err">Could not run: ${esc(err.message)}</span>`);
  } finally {
    running = false; refreshRun(); $("#run-note").textContent = ""; loadHistory(); loadMap(); loadAgenda();
  }
}

function setPhase(p) {
  const idx = PHASES.findIndex(([k]) => k === p);
  $("#phases").innerHTML = PHASES.map(([k, label], i) => `<li class="${i < idx ? "done" : i === idx ? "now" : ""}">${esc(label)}</li>`).join("");
}
function feed(html) {
  const li = document.createElement("li"); li.innerHTML = html; $("#feed").append(li);
  $("#feed").scrollTop = $("#feed").scrollHeight; return li;
}
const calls = {};
function onEvent(ev) {
  switch (ev.type) {
    case "run": current = ev.id; break;
    case "phase": setPhase(ev.phase); feed(`<strong>${esc(ev.label)}</strong>`); break;
    case "plan": $("#plan").innerHTML = planHtml(ev.plan); break;
    case "thinking": feed(`<span class="think">${esc(ev.text.slice(0, 600))}${ev.text.length > 600 ? "…" : ""}</span>`); break;
    case "note": feed(`<span>${esc(ev.text.slice(0, 800))}</span>`); break;
    case "tool_call": calls[ev.id] = feed(`<span class="src">${esc(ev.source)}</span>${esc(ev.tool.replaceAll("_", " "))} <span class="args">${esc(JSON.stringify(ev.args))}</span> <span class="muted">&hellip;</span>`); break;
    case "tool_result": {
      const li = calls[ev.id] || feed("");
      const tail = li.querySelector(".muted:last-child"); if (tail) tail.remove();
      li.insertAdjacentHTML("beforeend", ev.ok
        ? ` <strong>&rarr; ${ev.n ?? ""} result${ev.n === 1 ? "" : "s"}</strong>${ev.total ? ` <span class="muted">of ${esc(ev.total)}</span>` : ""}${ev.items?.length ? `<ul class="items">${ev.items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}${ev.diseases ? `<div class="mini muted">Diseases with evidence: ${ev.diseases.map(esc).join(", ")}</div>` : ""}`
        : ` <span class="err">&rarr; ${esc(ev.error)}</span>`);
      break;
    }
    case "sources": feed(`<strong>${ev.n} source records fetched</strong> <span class="muted">(only these can be quoted)</span>`); break;
    case "verification": feed(`<strong>Quote check:</strong> ${ev.verified} of ${ev.citations} quotes matched their source; ${ev.dropped} dropped; ${ev.removed} item(s) removed.`); break;
    case "support": feed(`<strong>Independent check:</strong> ${ev.verdicts.map((v) => `${esc(v.verdict)}`).join(", ") || "nothing to check"}`); break;
    case "error": setPhase(null); feed(`<span class="err"><strong>Stopped:</strong> ${esc(ev.error)}</span>`); break;
    case "done": setPhase("zz"); $("#phases").querySelectorAll("li").forEach((l) => (l.className = "done")); renderReport(ev.report, ev.plan, current); break;
  }
}

function planHtml(p) {
  return `<div class="r-plan"><strong>Plan.</strong> ${esc(p.interpretation)}
    ${p.fact_ids_used?.length ? `<div class="mini">Case facts used: ${p.fact_ids_used.map((i) => esc(facts[i]?.label || i)).join(", ")}</div>` : ""}
    ${p.unknowns_that_matter?.length ? `<div class="mini">Unknowns that could change the answer: ${p.unknowns_that_matter.map((i) => esc(facts[i]?.label || i)).join("; ")}</div>` : ""}
    <ol>${(p.steps || []).map((s) => `<li>${esc(s.goal)} <span class="mini muted">(${(s.tools || []).map(esc).join(", ")})</span></li>`).join("")}</ol>
    ${p.contradictions_to_check?.length ? `<div class="mini">Will look for evidence against: ${p.contradictions_to_check.map(esc).join("; ")}</div>` : ""}</div>`;
}

// ---------- report ----------
const factNames = (ids) => (ids || []).map((i) => `${esc(facts[i]?.label || i)}${facts[i] ? ` <span class="st ${esc(facts[i].status)}">${esc(facts[i].status)}</span>` : ""}`).join(", ");
const list = (xs) => (xs?.length ? `<ul>${xs.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<span class="muted">None noted.</span>`);
function citeHtml(c, contra) {
  const label = c.kind === "civic" ? `${c.title}${c.civic_citation ? `, citing ${c.civic_citation}` : ""}` : `${c.title}${c.journal ? `, ${c.journal}` : ""}${c.year ? ` (${c.year})` : ""}`;
  const extra = [c.preprint ? "preprint, not peer reviewed" : "", (c.types || []).filter((t) => !/journal article/i.test(t)).slice(0, 2).join(", ")].filter(Boolean).join(" · ");
  return `<div class="r-cite ${contra ? "contra" : ""}"><blockquote>&ldquo;${esc(c.quote)}&rdquo;</blockquote>
    <span class="seal">&#10003; Quote found in source</span>${c.new === false ? ` <span class="mini muted">(seen before)</span>` : ""} &middot; ${link(c.url, c.source_id)} &middot; ${esc(label)}${extra ? ` <span class="muted">(${esc(extra)})</span>` : ""}</div>`;
}
function findingHtml(f, i, runId) {
  const catCls = f.category === "preclinical" ? "pre" : f.category === "hypothesis" ? "hyp" : "cat";
  const sup = f.support && f.support.verdict === "overstated" ? `<p class="r-note"><strong>Independent check: may be overstated.</strong> ${esc(f.support.note)}</p>` : "";
  return `<article class="r-find" id="f${i}">
    <h3>${esc(f.title)}</h3>
    <div class="r-tags">${f.new_since_last ? `<span class="tag new">New</span>` : ""}${f.status ? `<span class="tag st-${esc(f.status)}">${esc(f.status)}</span>` : ""}<span class="tag ${catCls}">${esc(CAT[f.category] || f.category)}</span><span class="tag s-${esc(f.strength)}">${esc(STRENGTH[f.strength] || f.strength)}</span><span class="tag rel">${esc(REL[f.relevance.level] || f.relevance.level)}</span></div>
    <p class="expl">${esc(f.explanation)}</p>
    ${f.citations.map((c) => citeHtml(c)).join("")}
    ${sup}${(f.checks || []).map((c) => `<p class="mini muted">${esc(c)}</p>`).join("")}
    <dl>
      <dt>For her</dt><dd>${esc(f.relevance.explanation)}${f.relevance.fact_ids?.length ? `<div class="mini muted">Depends on: ${factNames(f.relevance.fact_ids)}</div>` : ""}</dd>
      <dt>Evidence against</dt><dd>${f.contradicting?.length ? f.contradicting.map((c) => `<p>${esc(c.summary)}</p>${c.citations.map((x) => citeHtml(x, true)).join("")}`).join("") : `<span class="muted">None found in this search.</span>`}</dd>
      <dt>Missing information</dt><dd>${list(f.missing_information)}</dd>
      <dt>Next steps</dt><dd>${list(f.next_steps)}</dd>
    </dl>
    ${runId ? `<div class="r-actions"><button class="btn small ghost" type="button" data-save="${i}">Save for appointment</button></div>${followHtml(`finding:${runId}:${i}`)}` : ""}
  </article>`;
}
function trialHtml(t) {
  const g = t.registry, sites = g.locations || [];
  const country = (facts.user_country?.value || "").toLowerCase();
  const near = country ? sites.filter((s) => (s.country || "").toLowerCase().includes(country)) : [];
  const shown = (near.length ? near : sites).slice(0, 8);
  return `<article class="r-find r-trial">
    <h3>${link(g.url, t.nct_id)}: ${esc(g.title)}</h3>
    <div class="r-tags">${t.new_since_last ? `<span class="tag new">New</span>` : ""}<span class="tag cat">${esc(CALL[t.summary_call] || t.summary_call)}</span><span class="tag ${g.status === "RECRUITING" ? "s-strong" : "s-limited"}">${esc((g.status || "").replaceAll("_", " ").toLowerCase())}</span></div>
    <div class="r-warn"><strong>Not an eligibility decision.</strong> Only the trial team can decide eligibility after screening. Registry details below are copied from ClinicalTrials.gov, not written by the agent.</div>
    <div class="r-reg"><span>Last updated <strong>${esc(g.last_update)}</strong></span><span>Phase <strong>${esc((g.phases || []).join(", ") || "n/a")}</strong></span><span>Sponsor <strong>${esc(g.sponsor)}</strong></span><span>Age <strong>${esc(g.min_age || "any")}${g.max_age ? `–${esc(g.max_age)}` : "+"}</strong></span></div>
    <p class="expl">${esc(t.why_relevant)}</p>
    ${t.criteria.length ? `<table><thead><tr><th>Criterion (quoted from the record)</th><th>Against her facts</th><th>Why</th></tr></thead><tbody>
      ${t.criteria.map((c) => `<tr><td>&ldquo;${esc(c.criterion)}&rdquo;</td><td><span class="ass ${esc(c.assessment)}">${esc(ASS[c.assessment])}</span></td><td>${esc(c.explanation)}${c.fact_ids?.length ? `<div class="mini muted">${factNames(c.fact_ids)}</div>` : ""}</td></tr>`).join("")}</tbody></table>` : ""}
    <dl>
      <dt>Unresolved</dt><dd>${list(t.unresolved)}</dd>
      <dt>Sites</dt><dd>${sites.length} site(s)${near.length ? `, ${near.length} in ${esc(facts.user_country.value)}` : country ? `, none listed in ${esc(facts.user_country.value)}` : ""}${shown.length ? `<ul>${shown.map((s) => `<li>${esc(s.facility)}, ${esc(s.city)}, ${esc(s.country)} <span class="muted">(${esc((s.status || "").toLowerCase().replaceAll("_", " "))})</span></li>`).join("")}</ul>` : ""}</dd>
      <dt>Official contacts</dt><dd>${(g.central_contacts || []).length ? `<ul>${g.central_contacts.map((c) => `<li>${esc(c.name)}${c.phone ? `, ${esc(c.phone)}` : ""}${c.email ? `, ${esc(c.email)}` : ""}</li>`).join("")}</ul>` : `<span class="muted">None listed; use the sites above or the registry page.</span>`}</dd>
    </dl></article>`;
}

function renderReport(rep, plan, runId) {
  const el = $("#results"); el.hidden = false;
  const v = rep.verification || {}, m = rep.meta || {};
  el.innerHTML = `
  <div class="r-bottom"><p class="mini muted">${{ discover: "Discovery scan", deep: "Deep research", quick: "Quick answer" }[m.mode] || "Question"}: ${esc(m.question || "")}</p><h2>${m.mode === "discover" ? "What is new and worth knowing" : "What we found"}</h2><p>${esc(rep.bottom_line)}</p>
    <div class="r-checks"><span><strong>${v.verified ?? 0}</strong> of ${v.citations ?? 0} quotes matched their source word for word</span><span><strong>${rep.removed?.length || 0}</strong> item(s) removed by the checks</span><span><strong>${rep.sources?.length || 0}</strong> records read</span>${m.tool_calls != null ? `<span>${m.tool_calls} tool calls, ${m.seconds}s, about $${m.est_cost_usd}</span>` : ""}</div></div>
  ${rep.findings.length ? `<section class="r-card"><h2>Findings (${rep.findings.length})</h2>${rep.findings.map((f, i) => findingHtml(f, i, runId)).join("")}</section>` : ""}
  ${rep.trials?.length ? `<section class="r-card"><h2>Trials to look into (${rep.trials.length})</h2>${rep.trials.map(trialHtml).join("")}</section>` : ""}
  ${rep.unknowns?.length ? `<section class="r-card"><h2>What we do not know that matters</h2><ul>${rep.unknowns.map((u) => `<li><strong>${esc(u.topic)}</strong>${facts[u.fact_id] ? ` <span class="st ${esc(facts[u.fact_id].status)}">${esc(facts[u.fact_id].status)}</span>` : ""}: ${esc(u.why_it_matters)} <em>How to find out:</em> ${esc(u.how_to_find_out)}</li>`).join("")}</ul></section>` : ""}
  ${rep.questions_for_clinicians?.length ? `<section class="r-card r-qs"><h2>Questions for her team</h2><ol>${rep.questions_for_clinicians.map((q) => `<li>${esc(q.question)}<span class="why">${esc(q.why)}</span></li>`).join("")}</ol><button class="btn small ghost" type="button" id="copy-qs">Copy questions</button> <button class="btn small ghost" type="button" onclick="window.print()">Print this report</button></section>` : ""}
  ${rep.limitations?.length ? `<section class="r-card"><h2>Limits of this investigation</h2>${list(rep.limitations)}</section>` : ""}
  ${rep.removed?.length ? `<section class="r-card r-removed"><h2>Removed by the checks (${rep.removed.length})</h2><p class="mini muted">Shown so nothing is hidden. These are not findings.</p><ul>${rep.removed.map((r) => `<li><strong>${esc(r.title)}</strong>: ${esc(r.reason)}</li>`).join("")}</ul></section>` : ""}
  <section class="r-card"><details><summary>All ${rep.sources?.length || 0} records the agent read</summary><ul class="mini">${(rep.sources || []).map((s) => `<li>${link(s.url, s.id)}: ${esc(s.title)}</li>`).join("")}</ul></details></section>`;
  $("#copy-qs")?.addEventListener("click", () => navigator.clipboard.writeText(rep.questions_for_clinicians.map((q, i) => `${i + 1}. ${q.question}`).join("\n")).catch(() => {}));
  el.querySelectorAll("[data-save]").forEach((b) => b.addEventListener("click", async () => {
    await api("/api/saved", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ run_id: runId, finding: rep.findings[+b.dataset.save] }) });
    b.textContent = "Saved"; b.disabled = true; loadSaved();
  }));
  el.scrollIntoView({ behavior: "smooth", block: "start" });
}

// ---------- notebook ----------
async function loadHistory() {
  if (!server) return;
  const runs = await api("/api/runs");
  $("#history").innerHTML = runs.length ? runs.map((r) => `<li><button type="button" data-run="${esc(r.id)}">${esc(r.question.slice(0, 110))}</button>
    <span class="mini muted block">${r.mode !== "standard" ? `${esc(r.mode)} &middot; ` : ""}${new Date(r.created * 1000).toLocaleString()} &middot; ${r.status === "done" ? `${r.n_findings} findings, ${r.n_trials} trials` : esc(r.status)}</span></li>`).join("") : `<li class="muted mini">None yet.</li>`;
}
$("#history").addEventListener("click", (e) => { const b = e.target.closest("[data-run]"); if (b) openRun(b.dataset.run); });
async function openRun(rid) {
  const r = await api(`/api/runs/${encodeURIComponent(rid)}`);
  $("#progress").hidden = false; $("#feed").innerHTML = ""; $("#plan").innerHTML = r.plan ? planHtml(r.plan) : "";
  setPhase(null);
  (r.events || []).filter((ev) => !["phase", "plan"].includes(ev.type)).forEach(onEvent);
  if (r.report) { $("#phases").innerHTML = PHASES.map(([, l]) => `<li class="done">${esc(l)}</li>`).join(""); renderReport(r.report, r.plan, r.id); }
  else if (r.error) feed(`<span class="err">${esc(r.error)}</span>`);
}
async function loadSaved() {
  if (!server) return;
  const s = await api("/api/saved"); savedItems = s; $("#cnt-appt").textContent = s.length ? `(${s.length})` : "";
  $("#saved").innerHTML = s.length ? s.map((x) => `<li>${esc(x.finding.title)} <span class="mini muted block">${esc(CAT[x.finding.category] || "")} &middot; ${x.finding.citations.map((c) => esc(c.source_id)).join(", ")}</span> <button type="button" data-unsave="${esc(x.id)}" class="mini">Remove</button></li>`).join("") : `<li class="muted mini">None yet.</li>`;
}
$("#saved").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-unsave]"); if (!b) return;
  await api(`/api/saved/${encodeURIComponent(b.dataset.unsave)}`, { method: "DELETE" }); loadSaved();
});

// ---------- evidence map ----------
async function loadMap() {
  if (!server) return;
  try { graph = await api("/api/map"); } catch { return; }
  byId = Object.fromEntries(graph.nodes.map((n) => [n.id, n]));
  // facts are listed only when something depends on them
  const linked = new Set(graph.edges.flatMap((e) => [e.src, e.dst]));
  graph.nodes = graph.nodes.filter((n) => n.type !== "fact" || linked.has(n.id));
  const nf = graph.nodes.filter((n) => n.type === "finding").length;
  $("#cnt-map").textContent = nf ? `(${nf})` : "";
  renderMapList();
}
const nodeTitle = (n) => n.type === "fact" ? `${n.label}${n.data?.value ? `: ${n.data.value}` : ""}` : n.label;
function nodeMeta(n) {
  if (n.type === "finding") return `${n.status || ""} · ${CAT[n.data.category] || n.data.category} · ${n.data.date || ""}`;
  if (n.type === "entity") return n.data.kind || "";
  if (n.type === "trial") return `${(n.status || "").toLowerCase().replaceAll("_", " ")} · checked ${n.data.retrieved || ""}`;
  if (n.type === "source") return `${n.data.kind || ""}${n.data.year ? ` · ${n.data.year}` : ""}`;
  if (n.type === "run") return `${n.data.mode || "standard"} · ${n.data.date || ""}`;
  return n.status || "";
}
function renderMapList() {
  const q = ($("#map-q").value || "").toLowerCase().trim();
  const match = (n) => !q || nodeTitle(n).toLowerCase().includes(q) || (n.data?.explanation || "").toLowerCase().includes(q);
  if (!graph.nodes.some((n) => n.type === "finding")) {
    $("#map-list").innerHTML = `<p class="muted mini">No investigations yet. Run one and its verified findings appear here.</p>`; return;
  }
  const reassess = graph.nodes.filter((n) => n.reassess).length;
  $("#map-list").innerHTML = (reassess ? `<p class="r-reassess">${reassess} finding(s) depend on case facts that have changed since they were made.</p>` : "")
    + NODE_GROUPS.map(([type, name]) => {
      const ns = graph.nodes.filter((n) => n.type === type && match(n));
      if (!ns.length) return "";
      return `<details ${["finding", "entity", "trial"].includes(type) || q ? "open" : ""}><summary>${esc(name)} (${ns.length})</summary><ul class="r-nodes">
        ${ns.map((n) => `<li><button type="button" data-node-id="${esc(n.id)}" aria-pressed="false">${n.reassess ? "&#8635; " : ""}${esc(nodeTitle(n))}<span class="mini muted block">${esc(nodeMeta(n))}</span></button></li>`).join("")}</ul></details>`;
    }).join("");
}
$("#map-q").addEventListener("input", renderMapList);
$("#map-list").addEventListener("click", (e) => { const b = e.target.closest("[data-node-id]"); if (b) showNode(b.dataset.nodeId); });
$("#map-detail").addEventListener("click", (e) => { const b = e.target.closest("[data-goto]"); if (b) showNode(b.dataset.goto); });

const nodeLink = (id) => byId[id] ? `<button class="linkbtn" type="button" data-goto="${esc(id)}">${esc(nodeTitle(byId[id]))}</button>` : esc(id.replace(/^\w+:/, ""));
function showNode(id) {
  const n = byId[id]; if (!n) return;
  document.querySelectorAll("#map-list [data-node-id]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.nodeId === id));
  const out = graph.edges.filter((e) => e.src === id), inc = graph.edges.filter((e) => e.dst === id);
  const d = n.data || {};
  let body = "";
  if (n.type === "finding") {
    body = `<div class="r-tags"><span class="tag st-${esc(n.status)}">${esc(n.status)}</span><span class="tag cat">${esc(CAT[d.category] || d.category)}</span><span class="tag s-${esc(d.strength)}">${esc(STRENGTH[d.strength] || d.strength)}</span><span class="tag rel">${esc(REL[d.relevance?.level] || "")}</span></div>
      ${(n.reassess || []).map((r) => `<p class="r-reassess">${esc(r)}</p>`).join("")}
      <p class="expl">${esc(d.explanation)}</p>
      ${(d.links || []).length ? `<div class="r-rel"><h3>The chain this finding supports</h3>${d.links.map((l) => `<div class="r-chain"><span class="ent">${esc(l.from)}</span><span class="rel">${esc(l.relation)}</span><span class="ent">${esc(l.to)}</span></div>`).join("")}</div>` : ""}
      ${(d.citations || []).map((c) => citeHtml(c)).join("")}
      ${(d.contradicting || []).map((c) => `<p><strong>Against:</strong> ${esc(c.summary)}</p>${c.citations.map((x) => citeHtml(x, true)).join("")}`).join("")}
      <p class="mini muted">From the investigation of ${esc(d.date)}: ${esc(d.question || "")}</p>`;
  } else if (n.type === "trial") {
    body = `<div class="r-warn"><strong>Not an eligibility decision.</strong> A lead to ask her team about. Registry status as of ${esc(d.retrieved)}; check the registry for changes.</div>
      <p>${link(d.url, d.nct_id)} &middot; ${esc((d.status || "").toLowerCase().replaceAll("_", " "))} &middot; phase ${esc((d.phases || []).join(", ") || "n/a")} &middot; ${esc(d.sponsor || "")} &middot; ${esc(d.n_sites)} site(s)</p>
      <p class="expl">${esc(d.why_relevant)}</p><p><strong>${esc(CALL[d.summary_call] || "")}</strong></p>
      ${(d.unresolved || []).length ? `<div class="r-rel"><h3>Unresolved</h3>${list(d.unresolved)}</div>` : ""}`;
  } else if (n.type === "fact") {
    body = `<p><span class="st ${esc(n.status)}">${esc(n.status)}</span> ${esc(d.value ?? "Unknown")}</p>${d.note ? `<p class="mini">${esc(d.note)}</p>` : ""}${d.source?.line ? `<p class="mini muted">${esc(d.source.report)}: &ldquo;${esc(d.source.line)}&rdquo;</p>` : ""}${d.ask ? `<p class="mini"><strong>How to find out:</strong> ${esc(d.ask)}</p>` : ""}`;
  } else if (n.type === "source") {
    body = `<p>${link(d.url, d.source_id)}${d.journal ? ` &middot; ${esc(d.journal)}` : ""}${d.year ? ` (${esc(d.year)})` : ""}${d.preprint ? " &middot; preprint, not peer reviewed" : ""}</p><p class="mini muted">First read ${esc(d.retrieved)}</p>`;
  } else if (n.type === "question" || n.type === "clinician_question") {
    body = `${d.why_it_matters || d.why ? `<p>${esc(d.why_it_matters || d.why)}</p>` : ""}${d.how_to_find_out ? `<p class="mini"><strong>How to find out:</strong> ${esc(d.how_to_find_out)}</p>` : ""}<p class="mini muted">Raised ${esc(d.date)}</p>`;
  } else if (n.type === "run") {
    body = `<p class="expl">${esc(d.bottom_line)}</p><p class="mini muted">${esc(d.mode || "standard")} &middot; ${esc(d.date)}</p>`;
  } else if (n.type === "entity") {
    body = `<p class="mini muted">${esc(d.kind)}</p>`;
  }
  const entOut = out.filter((e) => !RELNAME[e.rel]), entIn = inc.filter((e) => !RELNAME[e.rel]);
  const groupRel = (edges, dir) => {
    const by = {};
    edges.filter((e) => RELNAME[e.rel]).forEach((e) => (by[e.rel] = by[e.rel] || []).push(dir === "out" ? e.dst : e.src));
    return Object.entries(by).map(([rel, ids]) => `<div class="r-rel"><h3>${dir === "in" ? "Linked from: " : ""}${esc(RELNAME[rel])}</h3><ul>${[...new Set(ids)].map((x) => `<li>${nodeLink(x)}</li>`).join("")}</ul></div>`).join("");
  };
  const chains = [...entOut.map((e) => [id, e.rel, e.dst]), ...entIn.map((e) => [e.src, e.rel, id])];
  $("#map-detail").innerHTML = `<p class="mini muted">${esc(NODE_GROUPS.find(([t]) => t === n.type)?.[1] || n.type)}</p><h2>${esc(nodeTitle(n))}</h2>${body}
    ${chains.length ? `<div class="r-rel"><h3>Biological links from the evidence</h3>${chains.map(([a, r, b]) => `<div class="r-chain"><span class="ent">${a === id ? esc(byId[a]?.label || a) : nodeLink(a)}</span><span class="rel">${esc(r)}</span><span class="ent">${b === id ? esc(byId[b]?.label || b) : nodeLink(b)}</span></div>`).join("")}</div>` : ""}
    ${groupRel(out, "out")}${groupRel(inc, "in")}
    ${["finding", "entity", "trial", "question"].includes(n.type) ? `<h3 class="r-sub">Ask about this</h3>${followHtml(id)}` : ""}`;
  if (window.innerWidth < 960) $("#map-detail").scrollIntoView({ behavior: "smooth" });
}

// ---------- research agenda ----------
const SCORE_NAME = { patient_relevance: "Relevance to her", importance: "Importance", evidence_gap: "Evidence gap", actionability: "Useful with her team" };
async function loadAgenda() {
  if (!server) return;
  try { agendaItems = await api("/api/agenda"); } catch { return; }
  const open = agendaItems.filter((a) => a.status === "open");
  $("#cnt-agenda").textContent = open.length ? `(${open.length})` : "";
  $("#agenda").innerHTML = agendaItems.filter((a) => a.status !== "dismissed").map((a) => `<li class="${esc(a.status)}">
    <div class="prio">${esc(a.priority.toFixed(1))}<small>of 5</small></div>
    <div><p class="q">${esc(a.question)}</p><p class="why">${esc(a.why)}</p>
      <div class="r-bars">${Object.entries(SCORE_NAME).map(([k, l]) => `<span>${esc(l)}<b style="width:${(a.scores[k] || 0) * 9}px"></b></span>`).join("")}</div>
      <p class="mini muted">${a.origin === "seed" ? "From her record" : "Suggested by an investigation"}${a.status === "done" ? " &middot; investigated" : a.status === "running" ? " &middot; running" : ""}</p></div>
    <div class="acts">${a.status === "open" ? `<button class="btn small" type="button" data-launch="${esc(a.id)}">Investigate</button><button class="btn small ghost" type="button" data-dismiss="${esc(a.id)}">Not now</button>`
      : a.status === "done" && a.run_id ? `<button class="btn small ghost" type="button" data-open-run="${esc(a.run_id)}">See results</button>` : ""}</div></li>`).join("") || `<li class="muted">Nothing on the agenda.</li>`;
}
$("#agenda").addEventListener("click", async (e) => {
  const l = e.target.closest("[data-launch]"), d = e.target.closest("[data-dismiss]"), o = e.target.closest("[data-open-run]");
  if (l && !running && !needConsent()) {
    const item = agendaItems.find((a) => a.id === l.dataset.launch);
    showTab("investigate"); $("#q").value = item?.question || "";
    investigate({ agenda_id: l.dataset.launch });
  }
  if (d) { await api(`/api/agenda/${encodeURIComponent(d.dataset.dismiss)}/dismiss`, { method: "POST" }); loadAgenda(); }
  if (o) { showTab("investigate"); openRun(o.dataset.openRun); }
});

// ---------- appointment prep ----------
function renderAppointment() {
  const qs = graph.nodes.filter((n) => n.type === "clinician_question");
  $("#appt-q").innerHTML = qs.length ? qs.map((n, i) => `<li><input type="checkbox" id="aq${i}" data-text="${esc(n.label)}" ${i < 8 ? "checked" : ""}><label for="aq${i}">${esc(n.label)}${n.data.why ? `<span class="mini muted block">${esc(n.data.why)}</span>` : ""}</label></li>`).join("") : `<li class="muted mini">None yet. Each investigation adds questions.</li>`;
  $("#appt-f").innerHTML = savedItems.length ? savedItems.map((x, i) => `<li><input type="checkbox" id="af${i}" checked data-text="${esc(x.finding.title)}" data-sub="${esc(x.finding.citations.map((c) => c.source_id).join(", "))}"><label for="af${i}">${esc(x.finding.title)}<span class="mini muted block">${esc(CAT[x.finding.category] || "")} &middot; ${esc(STRENGTH[x.finding.strength] || "")} &middot; ${x.finding.citations.map((c) => esc(c.source_id)).join(", ")}</span></label></li>`).join("") : `<li class="muted mini">Use "Save for appointment" on any finding.</li>`;
  const ts = graph.nodes.filter((n) => n.type === "trial");
  $("#appt-t").innerHTML = ts.length ? ts.map((n, i) => `<li><input type="checkbox" id="at${i}" ${n.data.summary_call === "worth_asking_about" ? "checked" : ""} data-text="${esc(n.label)}" data-sub="${esc(`${(n.data.status || "").toLowerCase().replaceAll("_", " ")}, registry checked ${n.data.retrieved}. Not an eligibility decision.`)}"><label for="at${i}">${esc(n.label)}<span class="mini muted block">${esc(CALL[n.data.summary_call] || "")} &middot; ${esc((n.data.status || "").toLowerCase().replaceAll("_", " "))} &middot; registry checked ${esc(n.data.retrieved)}</span></label></li>`).join("") : `<li class="muted mini">None yet.</li>`;
}
$("#appt-print").addEventListener("click", () => {
  const pick = (sel) => [...document.querySelectorAll(`${sel} input:checked`)].map((i) => [i.dataset.text, i.dataset.sub]);
  const sec = (title, items) => items.length ? `<h2>${esc(title)}</h2><ol>${items.map(([t, s]) => `<li>${esc(t)}${s ? `<br><small>${esc(s)}</small>` : ""}</li>`).join("")}</ol>` : "";
  $("#print-sheet").innerHTML = `<h1>For the next appointment</h1><p><small>Prepared ${esc(new Date().toLocaleDateString())} with the Second Look research workspace. Research notes for discussion, not medical advice; every finding links to its source.</small></p>
    ${sec("Questions for her team", pick("#appt-q"))}${sec("Findings to discuss", pick("#appt-f"))}${sec("Trials to ask about", pick("#appt-t"))}`;
  document.body.classList.add("printing"); window.print(); document.body.classList.remove("printing");
});

(async () => {
  await loadStatus();
  if (server && (!server.access_code || code)) await loadAll();
  const start = location.hash.slice(1);
  if (["map", "agenda", "appointment"].includes(start)) showTab(start);
})();
