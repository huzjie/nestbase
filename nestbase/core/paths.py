"""Workspace layout.

A run owns exactly one directory under the home. Everything an operator might
need to inspect after a crash lives there, in plain files:

    <home>/runs/<run_id>/
        run.json          goal, seed, config fingerprint
        graph/facts.jsonl append-only fact log (the source of truth)
        graph/index.json  derived: title -> id map (rebuildable)
        journal/messages.jsonl
        sessions/<session_id>/stdout.log
        sessions/<session_id>/state.json
        reports/report.md
"""

import errno
import json
import os
import tempfile


class Home:
    """Filesystem home for a single orchestration run."""

    def __init__(self, root, run_id="local"):
        self.root = os.path.abspath(root)
        self.run_id = run_id

    # -- directories ----------------------------------------------------
    @property
    def run_dir(self):
        return os.path.join(self.root, "runs", self.run_id)

    @property
    def graph_dir(self):
        return os.path.join(self.run_dir, "graph")

    @property
    def journal_dir(self):
        return os.path.join(self.run_dir, "journal")

    @property
    def sessions_dir(self):
        return os.path.join(self.run_dir, "sessions")

    @property
    def reports_dir(self):
        return os.path.join(self.run_dir, "reports")

    @property
    def facts_path(self):
        return os.path.join(self.graph_dir, "facts.jsonl")

    @property
    def journal_path(self):
        return os.path.join(self.journal_dir, "messages.jsonl")

    @property
    def run_meta_path(self):
        return os.path.join(self.run_dir, "run.json")

    def session_dir(self, session_id):
        return os.path.join(self.sessions_dir, session_id)

    def ensure(self):
        for d in (self.run_dir, self.graph_dir, self.journal_dir,
                  self.sessions_dir, self.reports_dir):
            ensure_dir(d)
        return self

    def write_meta(self, meta):
        atomic_write(self.run_meta_path, json.dumps(meta, indent=2,
                                                    ensure_ascii=False))

    def read_meta(self):
        if not os.path.exists(self.run_meta_path):
            return {}
        with open(self.run_meta_path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def __repr__(self):
        return "<Home %s run=%s>" % (self.root, self.run_id)


def ensure_dir(path):
    try:
        os.makedirs(path)
    except OSError as exc:
        if exc.errno != errno.EEXIST:
            raise
    return path


def atomic_write(path, text):
    """Write via tempfile + rename so readers never see a half-written file.

    Long-horizon runs die at awkward moments; a truncated facts.jsonl is
    unrecoverable, a missing one is merely annoying.
    """
    ensure_dir(os.path.dirname(os.path.abspath(path)))
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)),
                              prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path


def append_jsonl(path, record):
    """Append one JSON record. Durability beats batching for a crash log."""
    ensure_dir(os.path.dirname(os.path.abspath(path)))
    line = json.dumps(record, sort_keys=True, ensure_ascii=False)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(line + "\n")
        fh.flush()
    return record


def read_jsonl(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                # A torn final line is expected after a hard kill. Skip it.
                continue
    return out
