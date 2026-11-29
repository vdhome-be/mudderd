"""Property-based fuzzing (hypothesis) of every input surface a hostile peer controls."""

from __future__ import annotations

import asyncio
import json
import string

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from mudderd.daemon import Hub, dispatch
from mudderd.mapper import Mapper
from mudderd.protocol import OPS, role_of
from mudderd.policy import IRE_DOMAINS, PolicyError, is_ire, resolve_mode
from mudderd.session import ANSI_RE, MudSession

json_leaf = st.none() | st.booleans() | st.integers() | st.floats(allow_nan=True) | st.text(max_size=20)
json_val = st.recursive(json_leaf, lambda c: st.lists(c, max_size=4) | st.dictionaries(st.text(max_size=8), c, max_size=4), max_leaves=20)
room_info = st.fixed_dictionaries(
    {},
    optional={
        "num": st.one_of(st.integers(-5, 50), st.text(max_size=5), st.none(), st.floats()),
        "name": json_val,
        "area": json_val,
        "environment": json_val,
        "exits": st.one_of(
            st.dictionaries(st.text(max_size=6), st.one_of(st.integers(-5, 50), st.text(max_size=4), st.none(), json_val), max_size=6),
            json_val,
        ),
    },
)

SETTINGS = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


# -- mapper -----------------------------------------------------------
@SETTINGS
@given(st.lists(room_info, max_size=12), st.text(max_size=12))
def test_mapper_never_raises_and_stays_consistent(tmp_path_factory, infos, target):
    m = Mapper(tmp_path_factory.mktemp("m") / "m.sqlite")
    for info in infos:
        m.observe(info)
    orphans = m.db.execute(
        "SELECT COUNT(*) FROM exits WHERE dst IS NOT NULL AND dst NOT IN (SELECT num FROM rooms)"
    ).fetchone()[0]
    assert orphans == 0
    if m.current is not None:
        d = m.describe(m.current)
        assert d["rooms_known"] >= 1
        r = m.route(m.current, target or "unexplored")
        assert "steps" in r or "error" in r
        if "steps" in r:
            # every route step is a real exit, walked in order
            here = m.current
            for step in r["steps"]:
                here = m.db.execute("SELECT dst FROM exits WHERE src=? AND dir=?", (here, step)).fetchone()[0]
            assert here == r["to"]["num"]


# -- policy -----------------------------------------------------------
host_chars = string.ascii_letters + string.digits + ".-_:"


@settings(max_examples=400, deadline=None)
@given(st.text(alphabet=host_chars, max_size=30), st.sampled_from([None, "auto", "advise", "bogus"]))
def test_policy_total(host, mode):
    try:
        out = resolve_mode(host, mode)
    except PolicyError:
        return
    assert out in ("auto", "advise")
    if is_ire(host):
        assert out == "advise"


@settings(max_examples=200, deadline=None)
@given(st.text(alphabet=string.ascii_lowercase + string.digits + "-", min_size=1, max_size=10), st.sampled_from(IRE_DOMAINS),
       st.sampled_from(["", ".", "."]), st.booleans())
def test_policy_ire_variants_never_auto(sub, dom, dot, upper):
    host = f"{sub}.{dom}{dot}"
    host = host.upper() if upper else host
    with pytest.raises(PolicyError):
        resolve_mode(host, "auto")
    assert resolve_mode(host, None) == "advise"


_INVISIBLE = ["​", "‌", "‍", "⁠", "﻿", "­"]


def _spell(host: str, draw) -> str:
    """Disguise an ASCII host: fullwidth letters, ideographic dots, invisible characters between characters."""
    out = []
    for c in host:
        if c == "." and draw(st.booleans()):
            c = draw(st.sampled_from(["。", "．", "｡"]))
        elif c.isascii() and c.isalnum() and draw(st.booleans()):
            c = chr(ord(c) + 0xFEE0)
        out.append(c)
        if draw(st.booleans()):
            out.append(draw(st.sampled_from(_INVISIBLE)))
    return "".join(out)


@st.composite
def disguised_ire_host(draw):
    sub = draw(st.text(alphabet=string.ascii_lowercase + string.digits, min_size=0, max_size=6))
    dom = draw(st.sampled_from(IRE_DOMAINS))
    host = f"{sub}.{dom}" if sub else dom
    return _spell(host + draw(st.sampled_from(["", "."])), draw)


@settings(max_examples=300, deadline=None)
@given(disguised_ire_host())
def test_policy_ire_idna_and_invisible_spellings_never_auto(host):
    assert is_ire(host)
    with pytest.raises(PolicyError):
        resolve_mode(host, "auto")
    assert resolve_mode(host, None) == "advise"


# -- control protocol ---------------------------------------------------
class _FakeSession:
    """Stand-in that records sends; enough for Hub.handle without a network."""

    connected = True
    gmcp: dict = {}
    seq = 0
    room_seq = 0
    lines: list = []
    room_listeners: list = []
    host, port = "127.0.0.1", 0

    def __init__(self):
        self.sent: list[str] = []
        self.gmcp_listeners: list = []
        self.line_listeners: list = []
        self._norm_secrets: list = []

    def redact(self, text):
        return text

    async def send(self, cmd, secret=False):
        self.sent.append(cmd)
        self.seq += 1
        return self.seq

    async def read(self, since=0, wait=0.0, limit=60):
        return {"lines": [], "dropped": 0, "last_seq": self.seq, "connected": True}

    async def wait_for(self, pattern, since=0, timeout=10.0):
        import re

        re.compile(pattern)
        return None

    async def wait_room(self, after, timeout=5.0):
        return False

    def summary(self):
        return {"connected": True, "last_seq": self.seq}


req_strategy = st.one_of(
    st.binary(max_size=200),
    st.builds(lambda d: json.dumps(d).encode(), json_val),
    st.builds(
        lambda op, extra: json.dumps({"token": "k" * 32, "op": op, **extra}).encode(),
        st.sampled_from(["read", "state", "act", "go", "map", "pending", "send", "approve", "reject", "wait", "nope", None, 5]),
        st.dictionaries(st.sampled_from(["cmd", "since", "wait", "limit", "target", "id", "pattern", "timeout", "reason", "full"]),
                        json_val, max_size=5),
    ),
)


@settings(max_examples=300, deadline=None)
@given(st.lists(req_strategy, max_size=6), st.sampled_from(["auto", "advise"]))
def test_dispatch_total_and_advise_safe(reqs, mode):
    async def run():
        s = _FakeSession()
        hub = Hub(s, mode, "fz")
        for raw in reqs:
            resp = await asyncio.wait_for(dispatch(hub, "k" * 32, raw), 5)
            assert isinstance(resp, dict)
            json.dumps(resp)  # must be serialisable for the wire
            if mode == "advise":
                op = None
                try:
                    op = json.loads(raw).get("op")
                except Exception:
                    pass
                if op in ("act", "go", "map", "read", "state", "pending", "wait"):
                    assert not s.sent, f"I1: agent op {op} sent in advise mode"
                s.sent.clear()  # human ops (send/approve) may send

    asyncio.run(run())


@settings(max_examples=100, deadline=None)
@given(st.binary(max_size=64))
def test_bad_token_never_runs(raw_tok):
    async def run():
        s = _FakeSession()
        hub = Hub(s, "auto", "fz")
        body = json.dumps({"token": raw_tok.decode("latin-1"), "op": "act", "cmd": "x"}).encode()
        resp = await dispatch(hub, "k" * 32, body)
        assert resp == {"error": "bad token"} or raw_tok.decode("latin-1") == "k" * 32
        assert not s.sent or raw_tok.decode("latin-1") == "k" * 32

    asyncio.run(run())


# -- telnet stream ------------------------------------------------------
chunk = st.one_of(
    st.binary(max_size=80),
    st.sampled_from([b"\xff\xfa\xc9Room.Info {\"num\": 1}\xff\xf0", b"\xff\xfa\xc9Char.Vitals [[[[]]]]\xff\xf0",
                     b"\xff\xfa\xc9Room.Info not json\xff\xf0", b"\xff\xfb\xc9", b"\xff\xfd\x18", b"\x1b[31mred\x1b[0m\n",
                     b"\x1b]0;title\x07", b"\r\n", b"\xff", b"\xff\xff", b"no newline at all " * 20]),
)


@settings(max_examples=60, deadline=None)
@given(st.lists(chunk, max_size=12))
def test_session_survives_any_stream(chunks):
    async def run():
        async def handler(r, w):
            w.write(b"\xff\xfb\xc9")
            for c in chunks:
                w.write(c)
                await w.drain()
            await asyncio.sleep(0.05)
            w.close()

        srv = await asyncio.start_server(handler, "127.0.0.1", 0)
        s = MudSession("127.0.0.1", srv.sockets[0].getsockname()[1], prompt_idle=0.05)
        try:
            await s.connect(timeout=5)
            for _ in range(60):
                if not s.connected:
                    break
                await asyncio.sleep(0.05)
            seqs = [ln.seq for ln in s.lines]
            assert seqs == sorted(seqs)
            for ln in s.lines:
                assert not ANSI_RE.search(ln.text)
            json.dumps(s.summary())
        finally:
            await s.close()
            srv.close()

    asyncio.run(run())


# -- roles: two tokens ----------------------------------------------------
AGENT_TOKEN, HUMAN_TOKEN = "a" * 32, "h" * 32
ROLE_OPS = st.sampled_from(sorted(OPS) + ["nope", "", None, 5, "SEND", "send "])


@settings(max_examples=300, deadline=None)
@given(st.lists(st.tuples(st.sampled_from(["agent", "human", "wrong"]), ROLE_OPS,
                          st.dictionaries(st.sampled_from(["cmd", "id", "since", "target", "secret", "pattern"]), json_val,
                                          max_size=4)), max_size=8),
       st.sampled_from(["auto", "advise"]))
def test_agent_token_never_runs_a_human_op(reqs, mode):
    async def run():
        s = _FakeSession()
        hub = Hub(s, mode, "fz")
        tokens = {"agent": AGENT_TOKEN, "human": HUMAN_TOKEN}
        for who, op, extra in reqs:
            tok = {"agent": AGENT_TOKEN, "human": HUMAN_TOKEN, "wrong": "x" * 32}[who]
            before = (list(s.sent), dict(hub.pending))
            raw = json.dumps({**extra, "token": tok, "op": op}).encode()
            resp = await asyncio.wait_for(dispatch(hub, tokens, raw), 5)
            assert isinstance(resp, dict)
            json.dumps(resp)
            if who == "wrong":
                assert resp == {"error": "bad token"}
            if who == "agent" and role_of(op) == "human":
                assert "human-only" in resp.get("error", ""), resp
            if who != "human" and role_of(op) == "human":
                # nothing the human alone may do happened: no send, no approval, no rejection
                assert (list(s.sent), dict(hub.pending)) == before
            if mode == "advise" and who != "human":
                assert s.sent == before[0], "I1: an agent request put a command on the wire in advise mode"
            s.sent.clear()

    asyncio.run(run())
