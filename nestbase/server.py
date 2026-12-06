"""Minimal HTTP control plane (stdlib http.server).

Three endpoints, and the constraint behind all of them: the operator is often
on a bad connection at 3am, so every response must be small, plain, and
complete enough to act on without a second call.

  GET  /health          liveness of the plane itself
  GET  /v1/packs        available scenario packs
  POST /v1/run          {pack, ticks, seed} -> run result + score
  POST /v1/recall       {run, query} -> nodes + token cost of the answer
  GET  /v1/spec         machine-readable description of the above

Threaded server, one worker thread per request, no keep-alive games.
"""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nestbase import __version__
from nestbase import driver
from nestbase.core.paths import Home
from nestbase.graph.store import FactStore
from nestbase.graph.index import recall, render, TitleIndex

SPEC = {
    "name": "nestbase", "version": __version__,
    "endpoints": [
        {"method": "GET", "path": "/health"},
        {"method": "GET", "path": "/v1/spec"},
        {"method": "GET", "path": "/v1/packs"},
        {"method": "POST", "path": "/v1/run",
         "body": {"pack": "recon", "ticks": 60, "seed": 20261206}},
        {"method": "POST", "path": "/v1/recall",
         "body": {"run": "run-recon-20261206", "query": "port",
                  "tier": "summary", "limit": 5}},
        {"method": "GET", "path": "/v1/graph?run=<id>"},
    ],
}

_LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    server_version = "nestbase/" + __version__
    root = os.path.abspath("artifacts")

    def log_message(self, fmt, *args):
        pass

    # -- plumbing -------------------------------------------------------
    def _send(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False, default=str).encode(
            "utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {"_error": "invalid json"}

    # -- routes ---------------------------------------------------------
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            return self._send(200, {"ok": True, "version": __version__})
        if path == "/v1/spec":
            return self._send(200, SPEC)
        if path == "/v1/packs":
            from nestbase.scenario.packs import PACKS
            return self._send(200, {"packs": [
                {"name": k, "items": len(v["items"]),
                 "goal": v["goal"][:120]} for k, v in sorted(PACKS.items())]})
        if path == "/v1/graph":
            qs = dict(x.split("=", 1) for x in
                      (self.path.split("?", 1) + [""])[1].split("&") if "=" in x)
            run = qs.get("run")
            if not run:
                return self._send(400, {"error": "run required"})
            store = FactStore(Home(self.root, run).facts_path)
            return self._send(200, store.stats())
        return self._send(404, {"error": "no route", "path": path})

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/v1/run":
            body = self._body()
            if "_error" in body:
                return self._send(400, body)
            pack = body.get("pack", "recon")
            ticks = int(body.get("ticks", 60))
            seed = int(body.get("seed", 20261206))
            with _LOCK:
                try:
                    fleet, res = driver.run(pack, ticks=ticks, seed=seed,
                                            root=self.root)
                except KeyError as exc:
                    return self._send(404, {"error": str(exc)})
                except Exception as exc:
                    return self._send(500, {"error": "%s: %s" % (
                        type(exc).__name__, exc)})
            return self._send(200, {"run_id": fleet.run_id,
                                    "result": res.summary(),
                                    "score": driver.score(fleet, res)})
        if path == "/v1/recall":
            body = self._body()
            if "_error" in body:
                return self._send(400, body)
            run = body.get("run")
            if not run:
                return self._send(400, {"error": "run required"})
            store = FactStore(Home(self.root, run).facts_path)
            if not len(store):
                return self._send(404, {"error": "empty or missing run",
                                        "run": run, "root": self.root})
            nodes, rep = recall(store, body.get("query", ""),
                                body.get("tier", "summary"),
                                int(body.get("limit", 5)),
                                index=TitleIndex().build(store))
            return self._send(200, {"report": rep,
                                    "markdown": render(nodes, rep["tier"],
                                                       width=240)})
        return self._send(404, {"error": "no route", "path": path})


def serve(host="127.0.0.1", port=8686, root="artifacts"):
    Handler.root = os.path.abspath(root)
    srv = ThreadingHTTPServer((host, port), Handler)
    sys_ = "http://%s:%d" % (host, port)
    print("nestbase listening on %s  (root=%s)" % (sys_, Handler.root))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
