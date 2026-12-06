"""Drive the HTTP control plane (starts a server on a free port, then exits).

    python examples/09_http_control_plane.py
"""

import json
import os
import sys
import tempfile
import threading
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from http.server import ThreadingHTTPServer
import nestbase.server as srv


def get(port, path):
    with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path),
                                timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def post(port, path, body):
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (port, path),
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    srv.Handler.root = os.path.abspath(tempfile.mkdtemp(prefix="nestbase-ex9-"))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    time.sleep(0.3)
    try:
        print("GET /health   ->", get(port, "/health"))
        print("GET /v1/packs ->", len(get(port, "/v1/packs")["packs"]), "packs")
        r = post(port, "/v1/run", {"pack": "research", "ticks": 60})
        print("POST /v1/run  -> stop=%s verified=%d" % (
            r["result"]["stop"], r["score"]["verified_solved"]))
        rc = post(port, "/v1/recall", {"run": r["run_id"],
                                       "query": "latency", "tier": "title"})
        print("POST /v1/recall -> %d nodes, %d tokens" % (
            rc["report"]["returned"], rc["report"]["tokens"]))
        print("GET /v1/spec  ->", len(get(port, "/v1/spec")["endpoints"]),
              "endpoints")
    finally:
        httpd.shutdown()


if __name__ == "__main__":
    main()
