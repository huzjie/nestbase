"""Read a fact graph at three depths and compare what each costs.

    python examples/02_graph_tiers.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase.graph.store import FactStore
from nestbase.graph.node import Fact, Evidence, Tier, Status
from nestbase.graph.index import recall, render, TitleIndex
from nestbase.graph.scoring import rank

FACTS = [
    ("target runs nginx 1.18", "Server header on :8080 shows nginx/1.18.0",
     "curl -I http://10.20.0.11:8080 -> Server: nginx/1.18.0"),
    ("nginx 1.18 has no known RCE", "advisory check: 1.18 not affected by the "
     "2024-xx ngx_http_mp4 issue", "nvd lookup 1.18.0 -> no matching CVE"),
    ("port 8080 serves the admin app", "http://10.20.0.11:8080/admin -> 200",
     "ffuf -> /admin [200, 4123 bytes]"),
    ("port 22 is filtered", "ssh filtered by a middlebox, not closed",
     "nmap -> 22/tcp filtered"),
]


def main():
    g = FactStore()
    for t, s, e in FACTS:
        g.add(Fact(t, s, [Evidence("tool-output", "probe", e)]))

    idx = TitleIndex().build(g)
    print("graph: %d nodes" % len(g))
    full = sum(n.token_cost(Tier.EVIDENCE) for n in g)
    print("reading everything at evidence depth: %d tokens\n" % full)

    for tier in Tier.ORDER:
        nodes, rep = recall(g, "nginx", tier, limit=3, index=idx)
        print("%-9s -> %d nodes, %d tokens (scan cost %d)" % (
            tier, rep["returned"], rep["tokens"], rep["scan_cost"]))
        for n in nodes:
            print("   ", n.render(tier, width=40).splitlines()[0])

    print("\n--- budgeted read ---")
    nodes, rep = recall(g, "port", Tier.SUMMARY, budget_tokens=20, index=idx)
    print("asked for 20 tokens, returned %d nodes at %d tokens" % (
        rep["returned"], rep["tokens"]))

    print("\n--- retraction stops propagation ---")
    victim = [n for n in g if "no known RCE" in n.title][0]
    g.retract(victim.id, "advisory lookup used the wrong product name")
    nodes, rep = recall(g, "RCE", Tier.TITLE, index=idx)
    print("after retract, querying 'RCE' returns %d nodes" % rep["returned"])

    print("\n--- ranking is explainable ---")
    from nestbase.graph.scoring import explain
    top = rank(list(g), 1000, top=1)[0][1]
    print(top.title)
    for k, v in explain(top, 1000).items():
        print("   %-16s %s" % (k, v))


if __name__ == "__main__":
    main()
