"""Server for the Research workspace: serves docs/ and the research API. By default it listens on 127.0.0.1 only.

Hosted (for example on Render, see render.yaml) it is meant to sit behind three settings:
  SLR_ACCESS_CODE        every /api call except /api/status needs this code in the X-Access-Code header
  SLR_MAX_RUNS_PER_DAY   investigations allowed per UTC day (0 or unset: no limit)
  SLR_ALLOWED_ORIGINS    sites allowed to call the API from a browser (default: the project's GitHub Pages site)

The model credential stays in this process (ANTHROPIC_API_KEY or an `ant auth login` profile). Nothing is sent to the
model provider until the browser posts a question with explicit consent, and the run refuses without it.
"""
from __future__ import annotations

import hmac
import json
import os
import threading
import time
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import ROOT, agent, context, tools
from .dossier import Dossier
from .notebook import Notebook

FOLLOWUPS = {  # action: (mode, question template)
    "simpler": ("quick", "Explain this more simply for a family member, in five sentences or fewer, and say what it does and does not mean for her: {label}"),
    "apply": ("quick", "How does this apply to her specifically? Name which of her case facts it depends on and which unknowns limit it: {label}"),
    "contradict": ("standard", "Search specifically for evidence that contradicts or limits this: {label}"),
    "mechanism": ("standard", "Investigate the biological mechanism behind this and how solid each step of it is: {label}"),
    "trials": ("standard", "Find clinical trials related to this that could matter for her, with the criteria still unresolved: {label}"),
    "deeper": ("deep", "Investigate this in depth, including the strongest evidence for and against: {label}"),
}
SETTING_KEYS = {"country": 80, "travel": 200, "language": 60, "other_notes": 300}
_busy = threading.Lock()


def _has_credentials() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config" / "anthropic").exists()


def create_app(nb: Notebook | None = None, model_factory=None) -> FastAPI:
    nb = nb or Notebook()
    dossier = Dossier(nb)
    dossier.seed()
    app = FastAPI(title="Second Look Research", docs_url=None, redoc_url=None)
    access_code = os.environ.get("SLR_ACCESS_CODE", "")
    max_runs = int(os.environ.get("SLR_MAX_RUNS_PER_DAY", "0") or 0)

    @app.middleware("http")
    async def require_code(request: Request, call_next):
        p = request.url.path
        if (access_code and p.startswith("/api/") and p != "/api/status" and request.method != "OPTIONS"
                and not hmac.compare_digest(request.headers.get("x-access-code", ""), access_code)):
            return JSONResponse({"detail": "Access code required."}, status_code=401)
        return await call_next(request)

    origins = [o.strip() for o in os.environ.get("SLR_ALLOWED_ORIGINS", "https://wilsonwu-ai.github.io").split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["content-type", "x-access-code"],
                       allow_private_network=True)  # lets the GitHub Pages page reach this server on 127.0.0.1

    def runs_today() -> int:
        day0 = time.time() - time.time() % 86400
        with nb._c() as c:
            return c.execute("select count(*) from runs where created >= ?", (day0,)).fetchone()[0]

    def user_notes():
        return {k: v for k, v in nb.settings().items() if k in SETTING_KEYS}

    try:
        dossier.backfill(context.build(context.CASE, user_notes()))
    except Exception:  # a damaged old run must not stop the workspace from starting
        pass

    @app.get("/")
    def home():
        return RedirectResponse("/second-look/research.html")

    @app.get("/api/followups")
    def followups():
        return {k: v[0] for k, v in FOLLOWUPS.items()}

    @app.get("/api/status")
    def status():
        return {"server": True, "credentials": _has_credentials(), "model": agent.MODEL, "effort": agent.EFFORT,
                "modes": {k: {"max_tool_calls": v[1], "effort": v[2]} for k, v in agent.MODES.items()},
                "busy": _busy.locked(), "max_tool_calls": agent.MAX_TOOL_CALLS, "access_code": bool(access_code),
                "runs_left_today": max(0, max_runs - runs_today()) if max_runs else None,
                "sources": sorted(set(tools.SOURCE_LABEL.values()))}

    @app.get("/api/context")
    def get_context():
        ctx = context.build(context.CASE, user_notes())
        return {**ctx, "model_text": context.for_model(ctx)}

    @app.get("/api/settings")
    def get_settings():
        return user_notes()

    @app.post("/api/settings")
    def set_settings(values: dict = Body(...)):
        clean = {}
        for k, v in values.items():
            if k not in SETTING_KEYS:
                raise HTTPException(400, f"Unknown setting {k}")
            v = str(v or "").strip()[: SETTING_KEYS[k]]
            try:
                tools.check_query(v)
            except tools.ToolError as e:
                raise HTTPException(400, str(e).replace("Query", "Note")) from None
            clean[k] = v
        nb.set_settings(clean)
        return user_notes()

    @app.post("/api/research")
    def research(body: dict = Body(...)):
        q = str(body.get("question", "")).strip()
        mode = str(body.get("mode") or "standard")
        focus, parent = "", None
        fu = body.get("followup")
        if fu:
            node = dossier.node(str(fu.get("node_id", "")))
            if not node or fu.get("action") not in FOLLOWUPS:
                raise HTTPException(400, "Unknown finding or follow-up action.")
            mode, tmpl = FOLLOWUPS[fu["action"]]
            q = tmpl.format(label=node["label"])
            parent = node["id"]
            d = node["data"]
            if node["type"] == "finding":
                focus = (f"{d['title']}\n{d['explanation']}\nCategory {d['category']}, strength {d['strength']}, status {node['status']}.\n"
                         + "\n".join(f"{c['source_id']}: \"{c['quote']}\"" for c in d.get("citations", [])))
            else:
                focus = f"{node['type']}: {node['label']}"
        agenda_id = body.get("agenda_id")
        if agenda_id:
            item = dossier.agenda_item(str(agenda_id))
            if not item:
                raise HTTPException(400, "Unknown agenda item.")
            q = item["question"]
        if mode not in agent.MODES:
            raise HTTPException(400, f"mode must be one of {sorted(agent.MODES)}")
        if mode == "discover" and not q:
            q = agent.DISCOVER_QUESTION
        consent = body.get("consent") or {}
        if not consent.get("send_case_facts"):
            raise HTTPException(403, "Consent is required before case facts are sent to the model provider.")
        if not 8 <= len(q) <= 800:
            raise HTTPException(400, "Ask a question of 8 to 800 characters.")
        try:
            tools.check_query(q)
        except tools.ToolError as e:
            raise HTTPException(400, str(e).replace("Query", "Question")) from None
        if not model_factory and not _has_credentials():
            raise HTTPException(503, "No model credential on the server. Set ANTHROPIC_API_KEY or run `ant auth login`, then restart.")
        if max_runs and runs_today() >= max_runs:
            raise HTTPException(429, f"This server's limit of {max_runs} investigations a day is used up. It resets at 00:00 UTC.")
        if not _busy.acquire(blocking=False):
            raise HTTPException(409, "An investigation is already running. Wait for it to finish.")
        rid = nb.new_run(q, {**consent, "mode": mode, "parent": parent, "agenda_id": agenda_id})
        seen = nb.seen_source_ids()
        prior = dossier.digest()
        notes = user_notes()
        if agenda_id:
            dossier.set_agenda(str(agenda_id), "running", rid)

        def stream():
            events, plan, report, error = [], None, None, None
            try:
                yield f"data: {json.dumps({'type': 'run', 'id': rid})}\n\n"
                model = model_factory() if model_factory else None
                for ev in agent.run(q, model=model, user_notes=notes, mode=mode, seen_ids=seen, prior=prior, focus=focus):
                    if ev["type"] == "done":
                        plan, report = ev["plan"], ev["report"]
                    elif ev["type"] == "error":
                        error = ev["error"]
                    if ev["type"] != "done":
                        events.append(ev)
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            except GeneratorExit:
                error = error or "The browser closed the stream before the run finished."
                raise
            finally:
                nb.finish(rid, events, plan, report, error)
                try:
                    if report and not error:
                        dossier.ingest(rid, report, context.build(context.CASE, notes), parent=parent)
                    if agenda_id:
                        dossier.set_agenda(str(agenda_id), "done" if report and not error else "open")
                finally:
                    _busy.release()

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/map")
    def evidence_map():
        return dossier.graph(context.build(context.CASE, user_notes()))

    @app.get("/api/agenda")
    def agenda():
        return dossier.agenda()

    @app.post("/api/agenda/{aid}/dismiss")
    def dismiss(aid: str):
        if not dossier.agenda_item(aid):
            raise HTTPException(404, "No such agenda item")
        dossier.set_agenda(aid, "dismissed")
        return {"ok": True}

    @app.get("/api/runs")
    def runs():
        return nb.runs()

    @app.get("/api/runs/{rid}")
    def run(rid: str):
        r = nb.run(rid)
        if not r:
            raise HTTPException(404, "No such run")
        return r

    @app.get("/api/saved")
    def saved():
        return nb.saved()

    @app.post("/api/saved")
    def save(body: dict = Body(...)):
        if not isinstance(body.get("finding"), dict):
            raise HTTPException(400, "finding must be an object")
        return {"id": nb.save_finding(str(body.get("run_id", "")), body["finding"], str(body.get("note", ""))[:500])}

    @app.delete("/api/saved/{sid}")
    def unsave(sid: str):
        nb.delete_saved(sid)
        return {"ok": True}

    app.mount("/", StaticFiles(directory=ROOT / "docs", html=True), name="docs")
    return app


def main(port: int = 8781, host: str = "127.0.0.1"):
    import uvicorn
    if host != "127.0.0.1" and not os.environ.get("SLR_ACCESS_CODE"):
        raise SystemExit("Refusing to listen beyond this machine without SLR_ACCESS_CODE set.")
    print(f"Second Look Research on http://{host}:{port}/second-look/research.html")
    uvicorn.run(create_app(), host=host, port=port, log_level="warning", proxy_headers=True)
