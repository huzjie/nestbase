"""Long-horizon goal packs.

Each pack is a goal plus a board of items with difficulty, value and a family.
Families matter for one specific reason: real long runs contain *families* of
near-identical tasks (the tenth /api endpoint is the same shape as the ninth),
and the whole value of a handover depends on whether the successor can spot
that. A pack that has no families cannot measure transfer.
"""


class Item(dict):
    """A dict with attribute access, so packs stay readable as data."""

    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k)


def _item(title, difficulty, value, family, hint=""):
    return Item(title=title, difficulty=difficulty, value=value,
                family=family, hint=hint)


PACKS = {
    # A realistic enumeration/recon workload: lots of easy items, a few hard
    # ones, and several families so transfer can be measured.
    "recon": {
        "goal": "Enumerate and characterise the external surface of an "
                "authorised target; produce a verified map of reachable "
                "endpoints with evidence for each.",
        "families": {
            "port": "nmap -sS -p- --min-rate 800 <host>",
            "path": "ffuf -u http://<host>/FUZZ -w common.txt -mc 200,301",
            "cve": "curl -sI http://<host>/ | grep -i server  (then map to "
                   "a version-specific advisory, confirm with a read-only probe)",
            "auth": "look for login forms, check for default creds ONLY if the "
                    "engagement allows it, else record the form and stop",
        },
        "items": [
            _item("top-1000 ports on 10.20.0.11", 0.25, 1.0, "port"),
            _item("top-1000 ports on 10.20.0.12", 0.25, 1.0, "port"),
            _item("top-1000 ports on 10.20.0.13", 0.25, 1.0, "port"),
            _item("full 65535 port sweep on 10.20.0.11", 0.7, 1.5, "port"),
            _item("web paths on :8080", 0.35, 1.2, "path"),
            _item("web paths on :8443 (TLS)", 0.5, 1.2, "path"),
            _item("server banner to advisory on :8080", 0.6, 1.8, "cve"),
            _item("server banner to advisory on :80", 0.55, 1.8, "cve"),
            _item("login surface inventory", 0.45, 1.0, "auth"),
            _item("TLS config review", 0.6, 1.1, "auth"),
            _item("correlate open ports with reachable vhosts", 0.85, 2.2, "path"),
            _item("write verified endpoint map with evidence", 0.4, 1.4, "path"),
        ],
    },
    # A research/engineering workload: fewer items, longer turns, harder.
    "research": {
        "goal": "Produce a reproducible evaluation of a candidate inference "
                "stack: measure cost per solved task, verify the numbers, and "
                "document the failure modes.",
        "families": {
            "measure": "time the same workload, average >= 5 repeats, report "
                       "median not mean",
            "verify": "recompute the headline number from raw rows, not from "
                      "the previous report",
            "write": "one claim per paragraph, each with its evidence ref",
        },
        "items": [
            _item("baseline latency, cold cache", 0.3, 1.2, "measure"),
            _item("baseline latency, warm cache", 0.3, 1.0, "measure"),
            _item("cost per solved task at current settings", 0.55, 1.8,
                  "measure"),
            _item("sweep concurrency 1..16", 0.65, 1.6, "measure"),
            _item("recompute the cost table from raw rows", 0.5, 1.5, "verify"),
            _item("audit the eval set for leaked samples", 0.8, 2.4, "verify"),
            _item("explain the 2x anomaly at c=8", 0.9, 2.2, "verify"),
            _item("write the findings doc", 0.4, 1.3, "write"),
        ],
    },
    # A saturated-context stress pack: deliberately long per-item work so the
    # recycling path gets exercised within a short wall clock.
    "saturation": {
        "goal": "Stress the recycling path: many medium items, low context "
                "limit, so every worker must hand over mid-flight.",
        "families": {
            "grind": "produce a long evidence trail per item",
        },
        "items": [_item("grind item %02d" % i, 0.35 + (i % 5) * 0.1, 1.0,
                        "grind") for i in range(1, 19)],
    },
    # A crash-heavy pack: workers die at known points, testing the reaper.
    "flaky": {
        "goal": "Same board as recon, but the environment kills workers "
                "mid-turn; the fleet must still finish.",
        "families": {
            "port": "nmap family", "path": "ffuf family",
        },
        "items": [_item("port item %02d" % i, 0.3, 1.0, "port")
                  for i in range(1, 9)] +
                 [_item("path item %02d" % i, 0.45, 1.2, "path")
                  for i in range(1, 6)],
        "faults": {"crash_every": 7, "rate": 0.35},
    },
}


def get_pack(name):
    if name not in PACKS:
        raise KeyError("unknown pack: %r (have %s)" % (name, sorted(PACKS)))
    return PACKS[name]


def names():
    return sorted(PACKS)
