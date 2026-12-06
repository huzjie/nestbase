"""Shared fixtures."""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nestbase.core.clock import FakeClock


def tmp_home():
    return tempfile.mkdtemp(prefix="nestbase-test-")


def clock(start=1764547200000):
    return FakeClock(start)


def fact(store, title, summary="s", parent=None, tags=None):
    from nestbase.graph.node import Fact, Evidence
    return store.add(Fact(title, summary,
                          [Evidence("observation", "test", summary)],
                          parent, tags))[0]
