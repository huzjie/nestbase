"""Preset loading: turn ``configs/*.yaml`` into a :class:`FleetConfig`.

The preset files are deliberately a *small* subset of YAML — nested mappings,
scalars, and inline flow mappings (``{a: 1, b: 2}``). No lists, no anchors, no
multi-document streams. That is enough for every fleet knob and means the
parser stays ~100 lines of stdlib instead of a dependency.

Two rules this module enforces, because both have bitten real setups:

1. **Unknown keys are errors, not warnings.** A typo like ``context_limt``
   would otherwise be silently ignored and you would spend an hour wondering
   why the window did not shrink. ``strict=True`` is the default.
2. **Type coercion is explicit.** ``"260000"`` and ``260000`` both become an
   int, but ``"lots"`` for a numeric field raises with the file, line, and
   offending key in the message.

Usage::

    from nestbase.config import load_preset
    cfg, meta = load_preset("configs/tight_context.yaml")
    driver.run("recon", config=cfg)
"""

import io
import os

from nestbase.core.errors import ConfigError
from nestbase.economy.pricing import TierSpec
from nestbase.orchestrator.fleet import FleetConfig

# ``ConfigError`` lives in ``core.errors`` so the whole package raises one
# class; re-exported here because this is where callers expect to find it.
__all__ = ["ConfigError", "parse_yaml", "load_yaml", "build_config",
           "load_preset", "apply_tiers"]


# ---------------------------------------------------------------------------
# mini YAML reader
# ---------------------------------------------------------------------------

def _strip_comment(line):
    """Remove a trailing ``#`` comment, respecting single/double quotes."""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "#":
            return line[:i]
    return line


def _scalar(tok):
    """Coerce one scalar token to bool / int / float / str / None."""
    t = tok.strip()
    if not t:
        return ""
    if len(t) >= 2 and t[0] == t[-1] and t[0] in ("'", '"'):
        return t[1:-1]
    low = t.lower()
    if low in ("true", "yes", "on"):
        return True
    if low in ("false", "no", "off"):
        return False
    if low in ("null", "none", "~"):
        return None
    try:
        return int(t)
    except ValueError:
        pass
    try:
        return float(t)
    except ValueError:
        pass
    return t


def _parse_flow_seq(text):
    """Parse ``[a, b, c]`` into a list. Returns None if not a flow sequence."""
    body = text.strip()
    if not (body.startswith("[") and body.endswith("]")):
        return None
    inner = body[1:-1].strip()
    if not inner:
        return []
    out = []
    depth = 0
    quote = None
    buf = io.StringIO()
    for ch in inner:
        if quote:
            buf.write(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.write(ch)
        elif ch in "{[":
            depth += 1
            buf.write(ch)
        elif ch in "}]":
            depth -= 1
            buf.write(ch)
        elif ch == "," and depth == 0:
            out.append(_scalar(buf.getvalue()))
            buf = io.StringIO()
        else:
            buf.write(ch)
    tail = buf.getvalue().strip()
    if tail:
        out.append(_scalar(tail))
    return out


def _parse_flow_map(text):
    """Parse ``{a: 1, b: two}`` into a dict. Returns None if not a flow map."""
    body = text.strip()
    if not (body.startswith("{") and body.endswith("}")):
        return None
    inner = body[1:-1].strip()
    out = {}
    if not inner:
        return out
    depth = 0
    quote = None
    buf = io.StringIO()
    for ch in inner:
        if quote:
            buf.write(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.write(ch)
        elif ch in "{[":
            depth += 1
            buf.write(ch)
        elif ch in "}]":
            depth -= 1
            buf.write(ch)
        elif ch == "," and depth == 0:
            _flow_pair(buf.getvalue(), out)
            buf = io.StringIO()
        else:
            buf.write(ch)
    tail = buf.getvalue().strip()
    if tail:
        _flow_pair(tail, out)
    return out


def _flow_pair(chunk, out):
    piece = chunk.strip()
    if not piece:
        return
    if ":" in piece:
        k, v = piece.split(":", 1)
        out[k.strip()] = _scalar(v)
    else:
        out[piece] = True


class _Reader(object):
    """Indentation-driven reader for the YAML subset described above."""

    def __init__(self, text, origin="<string>"):
        self.origin = origin
        self.lines = []
        for no, raw in enumerate(text.splitlines(), 1):
            line = _strip_comment(raw).rstrip()
            if not line.strip():
                continue
            indent = len(line) - len(line.lstrip(" "))
            self.lines.append([indent, line.strip(), no])
        self.i = 0

    def _err(self, no, msg):
        raise ConfigError("%s:%d: %s" % (self.origin, no, msg))

    def parse(self):
        if not self.lines:
            return {}
        value = self._block(self.lines[0][0])
        if self.i < len(self.lines):
            no = self.lines[self.i][2]
            self._err(no, "unexpected indentation")
        return value

    def _block(self, indent):
        if self.lines[self.i][1].startswith("- "):
            return self._seq(indent)
        return self._map(indent)

    def _seq(self, indent):
        out = []
        while self.i < len(self.lines):
            ind, text, no = self.lines[self.i]
            if ind < indent:
                break
            if ind > indent:
                self._err(no, "over-indented sequence item")
            if not text.startswith("- "):
                break
            self.i += 1
            out.append(_scalar(text[2:]))
        return out

    def _map(self, indent):
        out = {}
        while self.i < len(self.lines):
            ind, text, no = self.lines[self.i]
            if ind < indent:
                break
            if ind > indent:
                self._err(no, "over-indented mapping key")
            if ":" not in text:
                self._err(no, "expected 'key: value', got %r" % (text,))
            key, rest = text.split(":", 1)
            key = key.strip()
            rest = rest.strip()
            self.i += 1
            if rest:
                seq = _parse_flow_seq(rest)
                if seq is not None:
                    out[key] = seq
                    continue
                flow = _parse_flow_map(rest)
                out[key] = flow if flow is not None else _scalar(rest)
                continue
            # nested block?
            if self.i < len(self.lines) and self.lines[self.i][0] > ind:
                out[key] = self._block(self.lines[self.i][0])
            else:
                out[key] = {}
        return out


def parse_yaml(text, origin="<string>"):
    """Parse the supported YAML subset. Public so presets can be tested."""
    return _Reader(text, origin).parse()


def load_yaml(path):
    if not os.path.exists(path):
        raise ConfigError("preset not found: %s" % (path,))
    with io.open(path, "r", encoding="utf-8") as fh:
        return parse_yaml(fh.read(), path)


# ---------------------------------------------------------------------------
# schema validation
# ---------------------------------------------------------------------------

def _as_int(key, value, origin):
    if isinstance(value, bool):
        raise ConfigError("%s: %s must be an int, got a bool" % (origin, key))
    if isinstance(value, int):
        return value
    if isinstance(value, float) and float(value).is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            pass
    raise ConfigError("%s: %s must be an int, got %r" % (origin, key, value))


def _as_float(key, value, origin):
    if isinstance(value, bool):
        raise ConfigError("%s: %s must be a number, got a bool" % (origin, key))
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            pass
    raise ConfigError("%s: %s must be a number, got %r" % (origin, key, value))


def _as_bool(key, value, origin):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "yes", "on"):
            return True
        if low in ("false", "no", "off"):
            return False
    raise ConfigError("%s: %s must be a bool, got %r" % (origin, key, value))


def _as_str(key, value, origin):
    """Strings pass through; numbers are stringified.

    ``expected.recycles: 0`` and ``expected.recycles: "> 0"`` are both legal
    in a preset — one is a count, the other is a predicate.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _as_kinds(key, value, origin):
    """``kinds: [crash, timeout]`` -> ``["crash", "timeout"]``.

    Flow and block sequences both parse to a list; a bare scalar is accepted
    as a one-element list because ``kinds: crash`` is a natural way to write it.
    """
    if isinstance(value, list):
        return [str(v) for v in value]
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    if value is None:
        return []
    raise ConfigError("%s: %s must be a list, got %r" % (origin, key, value))


_FLEET_FIELDS = {
    "context_limit": _as_int,
    "saturated_ratio": _as_float,
    "max_attempts": _as_int,
    "window_ms": _as_int,
    "heartbeat_ttl_ms": _as_int,
    "max_sessions": _as_int,
    "max_ticks": _as_int,
    "seed": _as_int,
    "token_budget": _as_int,
    "usd_budget": _as_float,
}

_TIER_FIELDS = {
    "in_per_mtok": _as_float,
    "out_per_mtok": _as_float,
    "context_limit": _as_int,
    "speed_tok_s": _as_float,
    "quality": _as_float,
}

_GRAPH_FIELDS = {"merge_by_digest": _as_bool, "index": _as_str}
_BUS_FIELDS = {"mode": _as_str, "body_cap": _as_int}

# Sections this module validates the shape of but does not turn into
# FleetConfig fields. They come back in ``meta`` so a runner (or a benchmark
# harness reading ``expected``) can act on them.
_BUDGET_FIELDS = {"usd_limit": _as_float, "token_limit": _as_int,
                  "window_ms": _as_int}
_FAULTS_FIELDS = {"rate": _as_float, "kinds": _as_kinds}
_HANDOVER_FIELDS = {"max_inherited_tokens": _as_int, "require_fields": _as_int}
_EXPECTED_FIELDS = {"items_lost": _as_int, "extra_handovers": _as_str,
                    "recycles": _as_str, "verified": _as_int,
                    "min_facts": _as_int, "max_usd": _as_float}


def _check_keys(section, table, origin):
    for k in section:
        if k not in table:
            raise ConfigError(
                "%s: unknown key %r (known: %s)"
                % (origin, k, ", ".join(sorted(table))))


def _section(doc, name, table, origin):
    """Pull one optional sub-mapping, validating key names and types."""
    raw = doc.get(name) or {}
    label = "%s:%s" % (origin, name)
    if not isinstance(raw, dict):
        raise ConfigError("%s must be a mapping" % (label,))
    _check_keys(raw, table, label)
    out = {}
    for key, value in raw.items():
        out[key] = table[key](key, value, label)
    return out


def build_config(doc, origin="<string>", strict=True):
    """Turn a parsed preset document into ``(FleetConfig, meta)``.

    ``meta`` carries the sections this module does not model (``graph``,
    ``bus``, ``tiers``) so callers can introspect what the preset asked for
    without this module pretending to own those subsystems.
    """
    if not isinstance(doc, dict):
        raise ConfigError("%s: top level must be a mapping" % (origin,))

    known_sections = {"fleet", "tiers", "graph", "bus",
                      "budget", "faults", "handover", "expected"}
    if strict:
        for k in doc:
            if k not in known_sections:
                raise ConfigError(
                    "%s: unknown section %r (known: %s)"
                    % (origin, k, ", ".join(sorted(known_sections))))

    fleet_doc = doc.get("fleet") or {}
    if not isinstance(fleet_doc, dict):
        raise ConfigError("%s: 'fleet' must be a mapping" % (origin,))
    _check_keys(fleet_doc, _FLEET_FIELDS, origin + ":fleet")

    kwargs = {}
    for key, value in fleet_doc.items():
        kwargs[key] = _FLEET_FIELDS[key](key, value, origin + ":fleet")

    # ``budget.usd_limit`` / ``budget.token_limit`` are the same knobs as
    # ``fleet.usd_budget`` / ``fleet.token_budget``; accept whichever the
    # preset author wrote, but never let the two silently disagree.
    budget_doc = _section(doc, "budget", _BUDGET_FIELDS, origin)
    for src, dst in (("usd_limit", "usd_budget"), ("token_limit", "token_budget")):
        if src in budget_doc:
            if dst in kwargs and kwargs[dst] is not None:
                raise ConfigError(
                    "%s: %s set in both 'fleet.%s' and 'budget.%s'"
                    % (origin, dst, dst, src))
            kwargs[dst] = budget_doc[src]

    tiers = {}
    tiers_doc = doc.get("tiers") or {}
    if not isinstance(tiers_doc, dict):
        raise ConfigError("%s: 'tiers' must be a mapping" % (origin,))
    for name, spec in tiers_doc.items():
        if not isinstance(spec, dict):
            raise ConfigError(
                "%s:tiers.%s must be a mapping" % (origin, name))
        _check_keys(spec, _TIER_FIELDS, "%s:tiers.%s" % (origin, name))
        args = {}
        for key, value in spec.items():
            args[key] = _TIER_FIELDS[key](key, value,
                                          "%s:tiers.%s" % (origin, name))
        tiers[name] = TierSpec(name=name, **args)

    graph_doc = _section(doc, "graph", _GRAPH_FIELDS, origin)
    bus_doc = _section(doc, "bus", _BUS_FIELDS, origin)
    faults_doc = _section(doc, "faults", _FAULTS_FIELDS, origin)
    handover_doc = _section(doc, "handover", _HANDOVER_FIELDS, origin)
    expected_doc = _section(doc, "expected", _EXPECTED_FIELDS, origin)

    cfg = FleetConfig(**kwargs)
    if tiers:
        apply_tiers(cfg, tiers)

    meta = {
        "origin": origin,
        "tiers": sorted(tiers),
        "graph": graph_doc,
        "bus": bus_doc,
        "budget": budget_doc,
        "faults": faults_doc,
        "handover": handover_doc,
        "expected": expected_doc,
        "fleet_keys": sorted(fleet_doc),
    }
    return cfg, meta


def apply_tiers(cfg, tiers):
    """Install preset tier specs on ``cfg``, keeping FleetConfig's own API."""
    setter = getattr(cfg, "set_tier", None)
    if setter is not None:
        for spec in tiers.values():
            setter(spec)
        return cfg
    cfg.tiers = dict(getattr(cfg, "tiers", {}) or {})
    cfg.tiers.update(tiers)
    return cfg


def load_preset(path, strict=True):
    """Load ``configs/*.yaml`` into ``(FleetConfig, meta)``."""
    return build_config(load_yaml(path), origin=path, strict=strict)
