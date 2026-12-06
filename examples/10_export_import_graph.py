"""Move knowledge between runs: export a bundle, verify it, import it.

    python examples/10_export_import_graph.py
"""

import os
import sys
import json
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase import driver
from nestbase.graph.store import FactStore
from nestbase.graph.migrate import export_bundle, import_bundle, verify_bundle
from nestbase.graph.index import recall, TitleIndex


def main():
    root = tempfile.mkdtemp(prefix="nestbase-ex10-")
    fleet, res = driver.run("recon", ticks=300, root=root)
    print("source run: %d facts" % len(fleet.store))

    bundle = export_bundle(fleet.store, {"source": fleet.run_id,
                                         "pack": "recon"})
    path = os.path.join(root, "bundle.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(bundle, fh, indent=1, ensure_ascii=False)
    print("bundle written: %.1f KB" % (os.path.getsize(path) / 1024.0,))
    print("verify:", verify_bundle(bundle))

    # a fresh run for the same target starts with the previous knowledge
    g = FactStore()
    res2 = import_bundle(g, bundle)
    print("imported %d, merged %d" % (res2["imported"], res2["merged"]))

    nodes, rep = recall(g, "port", "title", limit=6,
                        index=TitleIndex().build(g))
    print("the new run can immediately answer 'port' with %d titles "
          "(%d tokens)" % (rep["returned"], rep["tokens"]))
    for n in nodes:
        print("   -", n.title[:80])

    print("\n--- tamper detection ---")
    bundle["nodes"][0]["title"] = "something else entirely"
    print("verify after tamper:", verify_bundle(bundle))


if __name__ == "__main__":
    main()
