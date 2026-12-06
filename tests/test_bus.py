import os
import unittest

from tests.helpers import tmp_home

from nestbase.bus.journal import Journal
from nestbase.bus.message import Message, Intent, claim, report
from nestbase.bus.cursor import Cursor, CursorStore
from nestbase.bus.channels import Channels
from nestbase.bus.protocol import validate, envelope, open_envelope
from nestbase.core.errors import ProtocolError


class TestMessage(unittest.TestCase):
    def test_directed_requires_recipient(self):
        with self.assertRaises(ProtocolError):
            Message("s", "r", Intent.ORDER, body="x")

    def test_report_may_omit_recipient(self):
        m = Message("s", "r", Intent.REPORT, body="done",
                    payload={"status": "ok"})
        self.assertIsNone(m.to)

    def test_unknown_intent_rejected(self):
        with self.assertRaises(ProtocolError):
            Message("s", "r", "shout", body="x")

    def test_body_capped(self):
        m = Message("s", "r", Intent.HEARTBEAT, body="x" * 5000)
        self.assertEqual(len(m.body), Message.BODY_CAP)
        self.assertTrue(m.truncated)

    def test_roundtrip(self):
        m = Message("s", "r", Intent.HEARTBEAT, body="beat")
        self.assertEqual(Message.from_dict(m.to_dict()).body, "beat")


class TestJournal(unittest.TestCase):
    def test_sequence_monotone(self):
        j = Journal(None)
        for i in range(5):
            j.emit(Message("s%d" % i, "r", Intent.HEARTBEAT, body="b"))
        self.assertEqual([e.message.seq for e in j], [1, 2, 3, 4, 5])

    def test_after_cursor(self):
        j = Journal(None)
        for i in range(4):
            j.emit(Message("s", "r", Intent.HEARTBEAT, body="b%d" % i))
        self.assertEqual(len(j.after(2)), 2)

    def test_filter_by_intent(self):
        j = Journal(None)
        j.emit(Message("s", "r", Intent.HEARTBEAT, body="a"))
        j.emit(Message("s", "r", Intent.REPORT, body="b",
                       payload={"status": "ok"}))
        self.assertEqual(len(j.after(0, intents=[Intent.REPORT])), 1)

    def test_filter_by_recipient(self):
        j = Journal(None)
        j.emit(Message("s", "r", Intent.ORDER, body="a", to="x",
                       payload={"task": "t", "priority": 1}))
        j.emit(Message("s", "r", Intent.HEARTBEAT, body="b"))
        self.assertEqual(len(j.after(0, to_me="x")), 2)
        self.assertEqual(len(j.after(0, to_me="y")), 1)

    def test_persistence(self):
        d = tmp_home()
        p = os.path.join(d, "m.jsonl")
        j = Journal(p)
        j.emit(Message("s", "r", Intent.HEARTBEAT, body="persist"))
        j2 = Journal(p)
        self.assertEqual(len(j2), 1)
        self.assertEqual(j2.head().message.body, "persist")

    def test_resume_seq_from_file(self):
        d = tmp_home()
        p = os.path.join(d, "m.jsonl")
        Journal(p).emit(Message("s", "r", Intent.HEARTBEAT, body="a"))
        j2 = Journal(p)
        j2.emit(Message("s", "r", Intent.HEARTBEAT, body="b"))
        self.assertEqual(j2.last()[0].message.seq, 2)

    def test_stats(self):
        j = Journal(None)
        j.emit(Message("s", "r", Intent.HEARTBEAT, body="a", cost_tokens=5))
        st = j.stats()
        self.assertEqual(st["messages"], 1)
        self.assertEqual(st["cost_tokens"], 5)


class TestCursor(unittest.TestCase):
    def test_advance_never_goes_back(self):
        c = Cursor(5)
        c.advance(3)
        self.assertEqual(c.offset, 5)
        c.advance(9)
        self.assertEqual(c.offset, 9)

    def test_inherit_from_predecessor(self):
        store = CursorStore()
        store.get("pred").advance(12)
        cur = store.inherit("pred", "succ")
        self.assertEqual(cur.offset, 12)

    def test_persist(self):
        d = tmp_home()
        p = os.path.join(d, "c.json")
        s = CursorStore(p)
        s.get("a").advance(7)
        s.flush()
        self.assertEqual(CursorStore(p).get("a").offset, 7)


class TestChannels(unittest.TestCase):
    def setUp(self):
        self.ch = Channels()
        self.j = Journal(None)
        self.j.emit(Message("s", "r", Intent.HEARTBEAT, topic="fleet",
                            body="a"))
        self.j.emit(Message("s", "r", Intent.ORDER, topic="t1", body="b",
                            to="x", payload={"task": "t1", "priority": 3}))

    def test_topic_filter(self):
        ch = self.ch.topic("t1")
        self.assertEqual(sum(1 for e in self.j.after(0) if ch.accepts(e.message)), 1)

    def test_direct_filter(self):
        ch = self.ch.direct("x")
        self.assertTrue(ch.accepts(self.j.last()[0].message))
        self.assertFalse(ch.accepts(self.j.head().message))

    def test_verb_channel(self):
        ch = self.ch.verb(Intent.ORDER)
        self.assertEqual(ch.name, "intent:order")

    def test_unknown_channel_subscribe_fails(self):
        with self.assertRaises(KeyError):
            self.ch.subscribe("nope", Cursor())


class TestProtocol(unittest.TestCase):
    def test_order_requires_task_priority(self):
        m = Message("s", "r", Intent.ORDER, body="go", to="x")
        with self.assertRaises(ProtocolError):
            validate(m)

    def test_undeclared_key_rejected(self):
        m = Message("s", "r", Intent.ORDER, body="go", to="x",
                    payload={"task": "t", "priority": 1, "sneaky": True})
        with self.assertRaises(ProtocolError):
            validate(m)

    def test_priority_range(self):
        m = Message("s", "r", Intent.ORDER, body="go", to="x",
                    payload={"task": "t", "priority": 42})
        with self.assertRaises(ProtocolError):
            validate(m)

    def test_report_status_vocabulary(self):
        m = Message("s", "r", Intent.REPORT, body="x",
                    payload={"status": "great"})
        with self.assertRaises(ProtocolError):
            validate(m)

    def test_valid_message_passes(self):
        m = Message("s", "r", Intent.REPORT, body="ok",
                    payload={"status": "ok"})
        self.assertIs(validate(m), m)

    def test_envelope_roundtrip(self):
        m = Message("s", "r", Intent.HEARTBEAT, body="beat")
        self.assertEqual(open_envelope(envelope(m)).body, "beat")

    def test_bad_version(self):
        with self.assertRaises(ProtocolError):
            open_envelope({"v": 99, "message": {}})


if __name__ == "__main__":
    unittest.main()
