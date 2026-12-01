"""Local backend for ui/guidebot.html. Run: python -m guidebot.server, then open http://localhost:8600

Standard library only. Listens on 127.0.0.1, so nothing outside this PC can reach it.
"""
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from guidebot import (admin, agency, analytics, answer_cache, attachments, auto_index, chat, claude_status, config,
                      history, regress, revo_rules, shares, updates, usage, lessons)

PORT = 8600
PAGE = config.ROOT / "ui" / "guidebot.html"
ADMIN_PAGE = config.ROOT / "ui" / "admin.html"
SHARE_PAGE = config.ROOT / "ui" / "share.html"


def _page(path) -> bytes:
    """A page with its shared scripts stamped by modified time (md.js?v=...), so a browser or Cloudflare never runs a
    stale copy against new page code. That mismatch broke the program list once and showed "Can't reach AskNick"."""
    html = path.read_text(encoding="utf-8")
    for name in ("md.js", "viewer.js"):
        v = int((path.parent / name).stat().st_mtime)
        html = re.sub(rf'src="(/?){re.escape(name)}"', rf'src="\g<1>{name}?v={v}"', html)
    return html.encode("utf-8")
# The page may also be opened straight from disk (file://), which sends Origin "null".
ALLOWED_ORIGINS = {"null", f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s\n" % (fmt % args))

    def _cors(self):
        origin = self.headers.get("Origin")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if ctype.startswith(("text/html", "text/javascript", "application/json")):
            self.send_header("Cache-Control", "no-cache")   # pages, scripts and API answers always come fresh
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def _stream(self, events):
        """Newline-delimited JSON, one event per line, flushed as it comes."""
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self._cors()
        self.end_headers()
        self.close_connection = True
        try:
            for ev in events:
                self.wfile.write((json.dumps(ev) + "\n").encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:
            self.wfile.write((json.dumps({"error": str(e)}) + "\n").encode())

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", "0")
        self._cors()
        self.end_headers()

    def _admin_get(self, path: str, query: dict):
        if not admin.allowed(self.headers):
            return self._json({"error": "admin only"}, 403)
        if path == "/admin":
            return self._send(200, _page(ADMIN_PAGE), "text/html; charset=utf-8")
        if path == "/admin/api/overview":
            return self._json({"programs": admin.overview()})
        if path == "/admin/api/agency":
            return self._json(agency.overview())
        if path == "/admin/api/chats":
            return self._json({"chats": history.list_chats(None, limit=500)})
        if path == "/admin/api/feedback":
            return self._json({"feedback": history.list_feedback()})
        if path == "/admin/api/analytics":
            return self._json(analytics.report(int(query.get("days", ["30"])[0] or 30)))
        if path == "/admin/api/revo":
            return self._json({"rules": revo_rules.load()})
        if path == "/admin/api/lessons":
            return self._json({"lessons": lessons.load()})
        if path == "/admin/api/regress":
            return self._json(regress.overview())
        if path == "/admin/api/index":
            return self._json(auto_index.status())
        if path == "/admin/api/claude":
            return self._json(_claude(self.headers))
        if path == "/admin/api/chat":
            c = history.get_chat(query.get("id", [""])[0])
            return self._json(c) if c else self._json({"error": "not found"}, 404)
        prog, file = query.get("program", [""])[0], query.get("file", [""])[0]
        if path == "/admin/api/doc":
            doc = admin.document(prog, file, fresh=query.get("fresh", [""])[0] == "1")
            return self._json(doc) if doc else self._json({"error": "not found"}, 404)
        if path == "/admin/page.png":
            png = admin.page_png(prog, file, int(query.get("page", ["1"])[0]))
            return self._send(200, png, "image/png") if png else self._json({"error": "not found"}, 404)
        self._json({"error": "not found"}, 404)

    def do_GET(self):
        url = urlparse(self.path)
        path = unquote(url.path)
        if path == "/admin" or path.startswith("/admin/"):
            self._admin_get(path, parse_qs(url.query))
        elif path in ("/", "/index.html"):
            self._send(200, _page(PAGE), "text/html; charset=utf-8")
        elif path in ("/md.js", "/viewer.js"):
            self._send(200, (PAGE.parent / path[1:]).read_bytes(), "text/javascript; charset=utf-8")
        elif path == "/logo.png":
            self._send(200, (PAGE.parent / "logo.png").read_bytes(), "image/png")
        elif path == "/logo-va.png":   # Uncle Sam's still badge (tools/make_badge.py)
            self._send(200, (PAGE.parent / "logo-va.png").read_bytes(), "image/png")
        elif path in ("/badge/ring.png", "/badge/mask.png", "/badge/nick.png", "/badge/sam.png"):
            self._send(200, (PAGE.parent / path[1:]).read_bytes(), "image/png")   # the animated badge's layers
        elif path.startswith("/s/"):   # a shared answer (shares.py); the page fetches it below
            self._send(200, _page(SHARE_PAGE), "text/html; charset=utf-8")
        elif path.startswith("/api/share/"):
            sh = shares.get(path.rsplit("/", 1)[1])
            self._json(sh) if sh else self._json({"error": "That link doesn't exist."}, 404)
        elif path == "/api/chats":
            self._json({"chats": history.list_chats(history.user(self.headers))})
        elif path.startswith("/api/chats/"):
            c = history.get_chat(path.rsplit("/", 1)[1], history.user(self.headers))
            self._json(c) if c else self._json({"error": "not found"}, 404)
        elif path == "/api/updates":   # the "what changed" banner over the chat (updates.py)
            sec = parse_qs(url.query).get("section", [""])[0]
            self._json({"updates": updates.recent(sec, chat.SECTIONS) if sec in chat.SECTIONS else []})
        elif path == "/api/programs":
            self._json({"programs": chat.programs_info(), "model": config.CHAT_MODEL,
                        "user": history.user(self.headers), "claude": _claude(self.headers),   # shown on the settings button
                        "admin": admin.allowed(self.headers)})   # Settings shows the Admin link to the admin only
        elif path == "/api/status":
            self._json({"model": config.CHAT_MODEL, "claude": _claude(self.headers)})   # bottom-left label
        elif path.startswith("/pdf/"):
            pdf = chat.find_pdf(Path(path[5:]).name)
            if pdf:
                self._send(200, pdf.read_bytes(), "application/pdf")
            else:
                self._json({"error": "not found"}, 404)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        # Pages here always send JSON. A plain cross-site form can't, so this stops another site posting
        # through a signed-in browser.
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            return self._json({"error": "json only"}, 415)
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 75 * 1024 * 1024:   # 5 attachments of 10 MB, base64, plus the chat
                return self._json({"error": "Those attachments are too big together. Send fewer at a time."}, 413)
            body = json.loads(self.rfile.read(size) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "bad json"}, 400)

        if path.startswith("/admin/"):
            # The custom header can't be sent cross-site without a preflight this server never allows,
            # so another site can't make a signed-in browser approve something.
            if not admin.allowed(self.headers) or self.headers.get("X-Admin") != "1":
                return self._json({"error": "admin only"}, 403)
            prog, file = body.get("program") or "", body.get("file") or ""
            if path == "/admin/api/approve-doc":
                res = admin.approve_document(prog, file, bool(body.get("fresh")), body.get("edits") or [])
                return self._json(res | ({"index": auto_index.schedule(f"{prog}: {file}")} if res.get("ok") else {}))
            if path == "/admin/api/approve-rules":
                return self._json(admin.approve_rules(prog, file))
            if path == "/admin/api/index":
                return self._stream(_reindex())
            if path == "/admin/api/agency/check":
                return self._stream(_agency_check())
            if path == "/admin/api/claude/check":
                claude_status.stale()
                return self._json(_claude(self.headers))
            if path == "/admin/api/revo/save":
                return self._json(revo_rules.save(body.get("rule") or {}, history.user(self.headers)))
            if path == "/admin/api/revo/delete":
                return self._json(revo_rules.delete(str(body.get("id") or "")))
            if path == "/admin/api/lessons/draft":
                fb = history.get_feedback(int(body.get("feedback") or 0))
                if not fb:
                    return self._json({"error": "not found"}, 404)
                try:
                    return self._json(lessons.draft(fb))
                except Exception as e:
                    return self._json({"error": f"Couldn't draft one ({type(e).__name__}). Write it by hand."})
            if path == "/admin/api/lessons/save":
                return self._json(lessons.save(body.get("lesson") or {}, history.user(self.headers)))
            if path == "/admin/api/lessons/delete":
                return self._json(lessons.delete(str(body.get("id") or "")))
            if path == "/admin/api/regress/run":
                sec = body.get("section") if body.get("section") in chat.SECTIONS else ""
                if not sec:
                    return self._json({"error": "pick a tab"}, 400)
                regress.start(sec, "run by hand", paid=bool(body.get("paid")))
                return self._json({"ok": True})
            if path == "/admin/api/agency/reviewed":
                return self._json(agency.mark_reviewed(str(body.get("id") or "")))
            return self._json({"error": "not found"}, 404)

        if path == "/api/chat":
            question = (body.get("question") or "").strip()
            try:
                atts = attachments.decode(body.get("attachments") or [])
            except attachments.AttachmentError as e:
                return self._json({"error": str(e)}, 400)
            if not question and not atts:
                return self._json({"error": "empty question"}, 400)
            question = question or ATTACHED_ONLY
            turns = [{"role": m["role"], "content": m["content"]} for m in body.get("history", [])
                     if m.get("role") in ("user", "assistant")]
            program = body.get("program") or ""
            section = body.get("section") if body.get("section") in chat.SECTIONS else ""
            model = _test_model(self.headers, body)
            chat_id = str(body.get("chat_id") or "")[:64]
            mp, ms = bool(body.get("mode_program")), bool(body.get("mode_scenario"))
            events = revo_rules.adding(_with_attachments(atts, question, lambda q: chat.respond(
                q, turns, program, mp, ms, section=section, model=model)), question, program, section)
            # A chat's first question is cached (answer_cache.py); stress runs send no chat id and never are.
            ck, hit = "", None
            if chat_id and not turns and not atts:
                ck = answer_cache.key(question, program, section, mp, ms, model)
                hit = answer_cache.get(ck)
            if hit:
                events = answer_cache.replay(hit)
            elif ck:
                events = answer_cache.caching(events, ck, question)
            # a chat across a whole section is saved under the section's name, so reopening it lands on that tab
            self._stream(_saving(events, chat_id, history.user(self.headers), question,
                                 program or section, "scenario" if ms else "guidelines",
                                 "cache" if hit else model or config.CHAT_MODEL))
        elif path == "/api/feedback":
            note = str(body.get("note") or "").strip()
            if not note or not str(body.get("question") or "").strip():
                return self._json({"error": "say what's wrong"}, 400)
            answer_cache.forget(str(body["question"]))   # the next person gets a fresh answer, not the wrong one
            fid = history.save_feedback(history.user(self.headers), str(body["question"]), str(body.get("answer") or ""),
                                        note, str(body.get("chat_id") or ""), str(body.get("program") or ""),
                                        str(body.get("section") or ""), str(body.get("mode") or ""))
            self._json({"ok": True, "id": fid})
        elif path == "/api/share":
            q, a = str(body.get("question") or ""), str(body.get("answer") or "")
            if not q.strip() or not a.strip():
                return self._json({"error": "nothing to share"}, 400)
            token = shares.create(history.user(self.headers), q, a, body.get("sources") or [], str(body.get("program") or ""))
            self._json({"ok": True, "path": f"/s/{token}"})
        elif path == "/api/deal-facts":   # "What if": the deal as stated so far, to prefill the scenario form
            self._json(_deal_facts(str(body.get("question") or ""), body.get("history") or []))
        elif path == "/api/chats/pin":
            self._json({"ok": history.pin_chat(str(body.get("id") or ""), history.user(self.headers), bool(body.get("pinned")))})
        elif path == "/api/chats/delete":
            self._json({"ok": history.delete_chat(str(body.get("id") or ""), history.user(self.headers))})
        else:
            self._json({"error": "not found"}, 404)


TEST_MODELS = {"claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5", config.LOCAL_MODEL}


def _test_model(headers, body) -> str:
    """Stress runs from this PC can pick the model ("model" in the body). Anyone through the tunnel gets the
    server's model, whatever they send."""
    model = str(body.get("model") or "")
    local = history.user(headers) == "local" and admin.allowed(headers)
    return model if local and model in TEST_MODELS else ""


ATTACHED_ONLY = "What does this say, and what do the guidelines require for it?"


def _with_attachments(atts, question, answer):
    """Attachments are read into text first ("asked" tells the page the full question for follow-ups), then the
    question with that text is answered like any other."""
    if atts:
        yield {"status": "Reading the attachment…" if len(atts) == 1 else f"Reading {len(atts)} attachments…"}
        try:
            question += attachments.block(atts)
        except Exception as e:   # a broken PDF, or no model could read the photo
            sys.stderr.write(f"Attachment read failed ({type(e).__name__}: {e})\n")
            msg = str(e) if isinstance(e, attachments.AttachmentError) else "The attachment couldn't be read. Try again in a minute."
            yield {"error": msg}
            return
        yield {"asked": question}
    yield from answer(question)


def _saving(events, chat_id, email, question, program, mode, model=""):
    """Passes the answer's events through, then saves the finished turn to that person's chat history, and a
    trace of every answer (stress runs included) for working out why one went wrong."""
    import time
    text, sources, t0, fallback = "", [], time.time(), False
    usage.begin()   # llm.py adds each model call's cost; recorded below with the engine that answered
    for ev in events:
        if "asked" in ev:   # the question with its attachments' text: that's what is saved and traced
            question = ev["asked"]
        fallback = fallback or bool(ev.get("fallback"))
        if "text" in ev:
            text += ev["text"]
        if "replace" in ev:
            text = ev["replace"]
        if "sources" in ev:
            sources = ev["sources"]
        yield ev
        if "error" in ev and not text:
            return   # nothing answered (an attachment couldn't be read): nothing to save
    history.save_turn(chat_id, email, question, text, program, mode, sources)
    run = usage.end()
    if run and run["calls"]:   # Python-only answers (deal lookups, calculators) call no model and cost nothing
        usage.record(email, run)
    try:
        history.save_trace(email, chat_id, question, program, mode, model, time.time() - t0,
                           fallback, sources, len(text))
    except Exception as e:
        sys.stderr.write(f"trace not saved: {e}\n")


def _deal_facts(question: str, turns: list) -> dict:
    """Python's read of the deal (no model): the same fill-in the deal reader does, plus value and ZIP."""
    from guidebot import answer
    turns = [{"role": m.get("role"), "content": str(m.get("content") or "")} for m in turns[-8:]
             if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    raw = answer.said_scenario(question, turns)
    said = " ".join([m["content"] for m in turns if m["role"] == "user"] + [question])
    zips = re.findall(r"\bZIP\s*(?:code\s*)?(\d{5})\b|\b(\d{5})(?:-\d{4})?\s*$", said, re.I)
    val = re.findall(r"(?:value|price|worth|appraised)[^$\d]{0,20}\$?\s*(\d[\d,.]*)\s*([km])?", said, re.I)
    value = None
    if val:
        n, unit = val[-1]
        try:
            value = int(float(n.replace(",", "")) * {"k": 1e3, "m": 1e6}.get(unit.lower(), 1))
        except ValueError:
            value = None
    prop = re.findall(r"non[- ]warrantable condo|condo|pud|[234][- ]unit|single family|sfr", said, re.I)
    return {"fico": raw.fico, "loan": raw.loan_amount, "occupancy": raw.occupancy, "purpose": raw.purpose,
            "property": prop[-1].lower() if prop else "", "value": value,
            "zip": next((a or b for a, b in reversed(zips)), "")}


def _logged(job):
    """Runs job(log) on its own thread, yielding each log line as a status event. Returns the lines."""
    import queue
    import threading
    lines, done = queue.Queue(), object()

    def work():
        try:
            job(lambda m: lines.put(str(m)))
            lines.put(done)
        except Exception as e:
            lines.put(e)
    threading.Thread(target=work, daemon=True).start()
    log = []
    while (item := lines.get()) is not done:
        if isinstance(item, Exception):
            raise item
        log.append(item)
        yield {"status": item}
    return log


def _index_job(log):
    from guidebot.ingest.indexer import sync_index
    sync_index(log=log)
    chat.reset_retriever()


auto_index.job = _index_job   # approvals index themselves a couple of minutes after the last one


def _reindex():
    """Updates the search index, streaming each line of its log as it happens."""
    log = yield from _logged(_index_job)
    log = [line for line in log if "exact copy of" not in line]   # the Ignite duplicates, skipped every run
    summary = "\n".join(f"- {line}" for line in log)
    yield {"replace": f"Index up to date.\n\n{summary}" if log else "Index up to date. Nothing had changed."}


def _agency_check():
    """Checks the agency guides now (the weekly check, run by hand), streaming its log."""
    log = yield from _logged(lambda log: agency.check(log=log, on_index=chat.reset_retriever))
    yield {"replace": "\n".join(f"- {line}" for line in log)}


def _claude(headers) -> dict:
    """The sidebar's model line: who answers right now (status cached 5 minutes) and this month's spend, everyone's
    for admin, your own for anyone else."""
    s = claude_status.status()
    return s | {"usage": usage.summary(None if admin.allowed(headers) else history.user(headers))}


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    agency.start_scheduler(on_index=chat.reset_retriever, log=lambda m: print(m, flush=True))
    regress.watch(chat.SECTIONS, log=lambda m: print(m, flush=True))   # reruns the stress cases when a guide changes
    print(f"Guidebot running at http://localhost:{PORT}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
