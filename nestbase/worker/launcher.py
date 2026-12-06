"""Launchers: how a session actually becomes something that can answer.

Three implementations behind one interface:

* `SimLauncher` -- a deterministic, *model-free* stand-in used for tests,
  benchmarks and the reference scenarios. It is not a fake LLM bolted on for
  show: it reads the prompt, looks up a scenario script, and returns the reply
  that script dictates, with token counts derived from real string lengths.
  That makes the orchestration layer measurable without a network or a key.
* `SubprocessLauncher` -- the real thing: spawn a CLI agent (`claude`, `codex`,
  anything that reads stdin and writes stdout) in a pseudo-tty-ish way, keep
  it alive, pump turns into it. This is the "open a session and type into the
  box" primitive, made explicit.
* `RecordingLauncher` -- wraps any launcher, writes every (prompt, reply) pair
  to disk so a live run can be replayed offline later.

The interface is intentionally tiny so a new backend is a 30-line adapter.
"""

import os
import shutil
import subprocess
import threading

from nestbase.core.errors import SessionLost
from nestbase.worker.session import Turn, SessionState


class Launcher(object):
    """Interface. `spawn` returns an opaque handle; `send` does one turn."""

    name = "abstract"

    def spawn(self, session):
        raise NotImplementedError

    def send(self, session, prompt, hint=None):
        raise NotImplementedError

    def kill(self, session):
        raise NotImplementedError

    def alive(self, session):
        return True


class SimLauncher(Launcher):
    """Deterministic script-driven launcher.

    Contract with the script: a callable `script(session, prompt, hint)` returns
    a dict with `reply`, optional `tool_calls`, optional `fail` (raise),
    optional `saturate_after` (tokens to pretend were consumed).
    """

    name = "sim"

    def __init__(self, script, clock=None, per_turn_overhead=180):
        self.script = script
        self.clock = clock
        self.per_turn_overhead = per_turn_overhead
        self._handles = {}

    def _now(self):
        return self.clock.now_ms() if self.clock else 0

    def spawn(self, session):
        self._handles[session.id] = {"spawned": self._now()}
        session.state = SessionState.RUNNING
        session.write_log("[sim] session %s spawned as %s/%s" % (
            session.id, session.role, session.tier))
        return session.id

    def send(self, session, prompt, hint=None):
        if session.state in SessionState.TERMINAL:
            raise SessionLost(session.id, "state=%s" % session.state)
        t0 = self._now()
        result = self.script(session, prompt, hint) or {}
        if result.get("fail"):
            session.append_turn(Turn(len(session.turns), prompt, "",
                                     tokens_in=self._count(prompt),
                                     tokens_out=0, ts_ms=t0,
                                     error=str(result["fail"]),
                                     duration_ms=result.get("duration_ms", 0)))
            session.state = SessionState.DEAD
            self._handles.pop(session.id, None)
            raise SessionLost(session.id, str(result["fail"]))
        reply = result.get("reply", "")
        tin = self._count(prompt) + self.per_turn_overhead
        tout = self._count(reply)
        if result.get("saturate_after") is not None:
            tout = max(tout, int(result["saturate_after"]))
        turn = Turn(len(session.turns), prompt, reply, tin, tout, t0,
                    result.get("tool_calls"), duration_ms=result.get(
                        "duration_ms", 0))
        session.append_turn(turn)
        if self.clock is not None and result.get("duration_s"):
            self.clock.advance(result["duration_s"])
        session.write_log("[sim] turn %d in=%d out=%d" % (
            turn.index, tin, tout))
        return turn

    def kill(self, session):
        self._handles.pop(session.id, None)
        if session.state not in SessionState.TERMINAL:
            session.state = SessionState.DEAD

    def alive(self, session):
        return session.id in self._handles

    @staticmethod
    def _count(text):
        # ~4 chars/token is a decent English/Chinese mixed estimate and, more
        # importantly, it is a *stable* one: benchmark numbers stay comparable.
        return max(1, (len(text or "") + 3) // 4)


class SubprocessLauncher(Launcher):
    """Run a CLI agent as a real child process and talk to it over stdio."""

    name = "subprocess"

    def __init__(self, argv, cwd=None, env=None, timeout_s=180,
                 prompt_prefix="", prompt_suffix="", clock=None,
                 stdin_template=None):
        self.argv = list(argv)
        self.cwd = cwd
        self.env = dict(os.environ if env is None else env)
        self.timeout_s = timeout_s
        self.prompt_prefix = prompt_prefix
        self.prompt_suffix = prompt_suffix or "\n"
        self.stdin_template = stdin_template
        self.clock = clock
        self._procs = {}
        self._lock = threading.Lock()

    def available(self):
        if not self.argv:
            return False
        exe = self.argv[0]
        if os.path.sep in exe:
            return os.path.exists(exe)
        return shutil.which(exe) is not None

    def spawn(self, session):
        if not self.available():
            raise SessionLost(session.id,
                              "launcher binary not found: %s" % self.argv[0])
        proc = subprocess.Popen(
            self.argv, cwd=self.cwd, env=self.env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", bufsize=1)
        with self._lock:
            self._procs[session.id] = proc
        session.state = SessionState.RUNNING
        session.write_log("[proc] spawned pid=%d argv=%s" % (
            proc.pid, " ".join(self.argv)))
        return proc.pid

    def send(self, session, prompt, hint=None):
        with self._lock:
            proc = self._procs.get(session.id)
        if proc is None or proc.poll() is not None:
            raise SessionLost(session.id, "process exited")
        payload = self.prompt_prefix + prompt + self.prompt_suffix
        t0 = self.clock.now_ms() if self.clock else 0
        try:
            proc.stdin.write(payload)
            proc.stdin.flush()
            reply = proc.stdout.readline()
        except (BrokenPipeError, OSError) as exc:
            session.state = SessionState.DEAD
            raise SessionLost(session.id, str(exc))
        if not reply:
            session.state = SessionState.DEAD
            raise SessionLost(session.id, "empty reply / EOF")
        turn = Turn(len(session.turns), prompt, reply,
                    tokens_in=SimLauncher._count(payload),
                    tokens_out=SimLauncher._count(reply), ts_ms=t0,
                    duration_ms=(self.clock.now_ms() - t0) if self.clock else 0)
        session.append_turn(turn)
        session.write_log("[proc] turn %d: %s" % (turn.index, reply[:200]))
        return turn

    def kill(self, session):
        with self._lock:
            proc = self._procs.pop(session.id, None)
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.close()
            except Exception:
                pass
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        if session.state not in SessionState.TERMINAL:
            session.state = SessionState.DEAD

    def alive(self, session):
        with self._lock:
            proc = self._procs.get(session.id)
        return proc is not None and proc.poll() is None


class RecordingLauncher(Launcher):
    """Wrap a launcher; append every exchange to a JSONL replay file."""

    name = "recording"

    def __init__(self, inner, path):
        self.inner = inner
        self.path = path
        self.name = "recording(%s)" % (inner.name,)

    def spawn(self, session):
        return self.inner.spawn(session)

    def send(self, session, prompt, hint=None):
        turn = self.inner.send(session, prompt, hint)
        from nestbase.core.paths import append_jsonl
        append_jsonl(self.path, {"session": session.id, "role": session.role,
                                 "prompt": prompt, "reply": turn.reply,
                                 "tokens": [turn.tokens_in, turn.tokens_out]})
        return turn

    def kill(self, session):
        return self.inner.kill(session)

    def alive(self, session):
        return self.inner.alive(session)


class ScriptedLauncher(Launcher):
    """Replay a recorded file. Used to re-run a live incident offline."""

    name = "scripted"

    def __init__(self, path):
        from nestbase.core.paths import read_jsonl
        self.path = path
        self._rows = read_jsonl(path)
        self._cursor = {}

    def spawn(self, session):
        self._cursor[session.id] = 0
        session.state = SessionState.RUNNING
        return session.id

    def send(self, session, prompt, hint=None):
        i = self._cursor.get(session.id, 0)
        rows = [r for r in self._rows if r.get("session") == session.id] \
            or self._rows
        if i >= len(rows):
            session.state = SessionState.DEAD
            raise SessionLost(session.id, "replay exhausted")
        row = rows[i]
        self._cursor[session.id] = i + 1
        tin, tout = row.get("tokens", [1, 1])
        turn = Turn(len(session.turns), prompt, row.get("reply", ""),
                    tin, tout, 0)
        session.append_turn(turn)
        return turn

    def kill(self, session):
        if session.state not in SessionState.TERMINAL:
            session.state = SessionState.DEAD
