"""One telnet connection to a MUD: text line buffer plus GMCP state."""

from __future__ import annotations

import asyncio
import re
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

import telnetlib3
from telnetlib3.client import TelnetClient

ANSI_RE = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[@-Z\\-_]")
CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\x80-\x9f]")  # C0/C1 controls except tab
MAX_LINE = 4000  # chars per line kept; longer lines are truncated with a marker
MAX_BUF = 16000  # a partial line this long without a newline is flushed
MIN_SECRET = 6  # shorter secrets would mask common words, so `send --secret` refuses them

# Generic modules first; IRE games (Achaea etc.) honour the same names.
GMCP_MODULES = [
    "Char 1",
    "Char.Vitals 1",
    "Char.Status 1",
    "Char.Items 1",
    "Char.Skills 1",
    "Room 1",
    "Room.Info 1",
    "Comm.Channel 1",
]


# Packages that describe a whole new thing each time (a new room), so stale keys must not linger.
REPLACE_PACKAGES = {"Room.Info"}


class _Client(TelnetClient):
    """telnetlib3 client that forwards every GMCP message to a callback."""

    def __init__(self, *args: Any, on_gmcp_cb: Callable[[str, Any], None] | None = None, **kw: Any):
        self._on_gmcp_cb = on_gmcp_cb
        super().__init__(*args, **kw)

    def on_gmcp(self, package: str, data: Any) -> None:
        super().on_gmcp(package, data)
        if self._on_gmcp_cb is not None:
            self._on_gmcp_cb(package, data)


@dataclass
class Line:
    seq: int
    t: float
    kind: str  # "out" from the MUD, "in" sent by us, "sys" harness notes
    text: str


class MudSession:
    def __init__(
        self,
        host: str,
        port: int,
        *,
        maxlines: int = 3000,
        prompt_idle: float = 0.3,
        log_path: Path | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.prompt_idle = prompt_idle
        self.lines: deque[Line] = deque(maxlen=maxlines)
        self.seq = 0
        self.gmcp: dict[str, Any] = {}
        self.gmcp_seq = 0
        self.room_seq = 0  # bumps on every Room.Info
        self.room_listeners: list[Callable[[dict[str, Any]], Any]] = []
        self.close_listeners: list[Callable[[], Any]] = []  # called when the REMOTE side drops us
        self.gmcp_listeners: list[Callable[[str, Any], Any]] = []  # every GMCP message, after redaction
        self.line_listeners: list[Callable[[str], Any]] = []  # every MUD output line, after redaction
        self._closing = False
        self.connected = False
        self._log = log_path.open("a", encoding="utf-8") if log_path else None
        self._secrets: set[str] = set()
        self._norm_secrets: list[str] = []
        self._cond = asyncio.Condition()
        self._reader: Any = None
        self._writer: Any = None
        self._task: asyncio.Task[None] | None = None

    # -- connection -----------------------------------------------------
    async def connect(self, timeout: float = 15.0) -> None:
        self._closing = False
        self.gmcp.pop("Room.Info", None)  # a new link starts outside the world until the server says otherwise
        def factory(**kw: Any) -> _Client:
            return _Client(on_gmcp_cb=self._on_gmcp, gmcp_modules=GMCP_MODULES, **kw)

        self._reader, self._writer = await asyncio.wait_for(
            telnetlib3.open_connection(
                self.host,
                self.port,
                client_factory=factory,
                encoding="utf8",
                encoding_errors="replace",
                term="xterm",
                cols=120,
                rows=40,
                connect_minwait=0.2,
            ),
            timeout,
        )
        self.connected = True
        await self._add("sys", f"connected to {self.host}:{self.port}")
        self._task = asyncio.create_task(self._pump())

    async def close(self) -> None:
        self._closing = True
        if self._writer is not None:
            self._writer.close()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        self.connected = False
        if self._log is not None:
            self._log.close()
            self._log = None

    async def _pump(self) -> None:
        buf = ""
        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(
                        self._reader.read(4096), timeout=self.prompt_idle if buf else None
                    )
                except asyncio.TimeoutError:
                    # A partial line followed by silence is a prompt.
                    await self._add("out", buf)
                    buf = ""
                    continue
                if not chunk:
                    break
                buf += ANSI_RE.sub("", chunk).replace("\r", "")
                *full, buf = buf.split("\n")
                if len(buf) > MAX_BUF:  # hostile endless line: flush instead of growing forever
                    full.append(buf)
                    buf = ""
                for text in full:
                    await self._add("out", text)
        finally:
            if buf:
                await self._add("out", buf)
            self.connected = False
            if not self._closing:
                await self._add("sys", "connection closed by remote")
                for fn in self.close_listeners:
                    try:
                        fn()
                    except Exception as exc:
                        await self._add("sys", f"close listener error: {exc}")

    # -- secret redaction ------------------------------------------------
    def redact(self, text: str) -> str:
        """Mask every secret we have sent, in case the server echoes it back.

        Case-insensitive, and tolerant of separators between characters (spaced or punctuated
        echoes).
        """
        if not self._norm_secrets or not text:
            return text
        # Linear scan: compare on the alphanumeric, lowercased projection, then mask the original span.
        idx = [i for i, c in enumerate(text) if c.isalnum()]
        norm = "".join(text[i].lower() for i in idx)
        spans: list[tuple[int, int]] = []
        for sec in self._norm_secrets:
            k = norm.find(sec)
            while k != -1:
                spans.append((idx[k], idx[k + len(sec) - 1] + 1))
                k = norm.find(sec, k + 1)
        if not spans:
            return text
        spans.sort()
        out, pos = [], 0
        for a, b in spans:
            if b <= pos:
                continue
            out.append(text[pos:max(a, pos)])
            out.append("***")
            pos = b
        out.append(text[pos:])
        return "".join(out)

    def _redact_obj(self, obj: Any) -> Any:
        if not self._secrets:
            return obj
        if isinstance(obj, str):
            return self.redact(obj[:MAX_LINE])
        if isinstance(obj, dict):
            return {self._redact_obj(k): self._redact_obj(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self._redact_obj(v) for v in obj]
        return obj

    def _on_gmcp(self, package: str, data: Any) -> None:
        key = self.redact(package.strip())
        data = self._redact_obj(data)
        if key in REPLACE_PACKAGES:
            self.gmcp[key] = data
        elif isinstance(data, dict) and isinstance(self.gmcp.get(key), dict):
            self.gmcp[key].update(data)
        else:
            self.gmcp[key] = data
        self.gmcp_seq += 1
        for gfn in self.gmcp_listeners:
            try:
                gfn(key, data)
            except Exception:
                pass
        if key == "Room.Info" and isinstance(data, dict):
            self.room_seq += 1
            for fn in self.room_listeners:
                try:
                    fn(data)
                except Exception as exc:  # a listener bug must not kill the session
                    asyncio.get_running_loop().create_task(self._add("sys", f"room listener error: {exc}"))
        if self._log:
            self._log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} gmcp {key} {data!r}\n")
            self._log.flush()
        asyncio.get_running_loop().create_task(self._notify())

    async def _notify(self) -> None:
        async with self._cond:
            self._cond.notify_all()

    async def _add(self, kind: str, text: str) -> None:
        self.seq += 1
        text = CTRL_RE.sub("", ANSI_RE.sub("", text))
        if len(text) > MAX_LINE:
            text = text[:MAX_LINE] + f" [truncated {len(text) - MAX_LINE} chars]"
        text = self.redact(text)
        line = Line(self.seq, time.time(), kind, text)
        self.lines.append(line)
        if kind == "out":
            for lfn in self.line_listeners:
                try:
                    lfn(text)
                except Exception:
                    pass
        if self._log:
            self._log.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {kind} {text}\n")
            self._log.flush()
        await self._notify()

    # -- actions --------------------------------------------------------
    async def send(self, command: str, *, secret: bool = False) -> int:
        if not self.connected:
            raise ConnectionError(
                "not connected: the MUD closed the link. Next step: `mud stop` then `mud start` again."
            )
        if secret and len(command) < MIN_SECRET:
            raise ValueError(
                f"a secret must be at least {MIN_SECRET} characters so it can be masked reliably; nothing was sent. "
                "Next step: use a password of at least that length, or send the text without --secret if it is not sensitive."
            )
        if secret:
            self._secrets.add(command)
            # a login line like "connect user pass": also mask the last word on its own
            last = command.split()[-1] if command.split() else ""
            if len(last) >= MIN_SECRET:
                self._secrets.add(last)
            norm = {"".join(c.lower() for c in sec if c.isalnum()) for sec in self._secrets}
            self._norm_secrets = sorted((n for n in norm if len(n) >= MIN_SECRET), key=len, reverse=True)
        self._writer.write(command + "\r\n")
        await self._add("in", "***" if secret else command)
        return self.seq

    async def read(self, since: int = 0, wait: float = 0.0, limit: int = 60) -> dict[str, Any]:
        """Lines with seq > since. With wait, block until output arrives, then let it settle."""
        if wait > 0 and self.seq <= since:
            async with self._cond:
                try:
                    await asyncio.wait_for(self._cond.wait_for(lambda: self.seq > since), wait)
                except asyncio.TimeoutError:
                    pass
        if wait > 0 and self.seq > since:
            await self._settle()
        new = [ln for ln in self.lines if ln.seq > since]
        dropped = max(0, len(new) - limit)
        return {
            "lines": [asdict(ln) for ln in _collapse_blank(new[-limit:])],
            "dropped": dropped,
            "last_seq": self.seq,
            "connected": self.connected,
        }

    async def wait_for(self, pattern: str, since: int = 0, timeout: float = 10.0,
                       literal: bool = False) -> dict[str, Any] | None:
        """Block until a MUD output line with seq > since matches pattern (regex, or literal text); return it or None."""
        rx = re.compile(re.escape(pattern[:200]) if literal else pattern[:200])
        deadline = time.monotonic() + timeout

        def hit() -> Line | None:
            return next((ln for ln in self.lines if ln.seq > since and ln.kind == "out" and rx.search(ln.text)), None)

        async with self._cond:
            while (found := hit()) is None:
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                try:
                    await asyncio.wait_for(self._cond.wait(), left)
                except asyncio.TimeoutError:
                    return None
        return asdict(found)

    async def wait_room(self, after: int, timeout: float = 5.0) -> bool:
        """Block until a Room.Info newer than room_seq `after` arrives."""
        async with self._cond:
            try:
                await asyncio.wait_for(self._cond.wait_for(lambda: self.room_seq > after), timeout)
                return True
            except asyncio.TimeoutError:
                return False

    async def _settle(self, max_wait: float = 3.0) -> None:
        """Wait until no new line for prompt_idle seconds (one response is usually a burst)."""
        deadline = time.monotonic() + max_wait
        last = self.seq
        while time.monotonic() < deadline:
            await asyncio.sleep(self.prompt_idle)
            if self.seq == last:
                return
            last = self.seq

    def summary(self) -> dict[str, Any]:
        """Compact state for the agent, built from GMCP instead of prose."""
        g = self.gmcp
        room = g.get("Room.Info") or {}
        out: dict[str, Any] = {
            "connected": self.connected,
            "last_seq": self.seq,
            "vitals": clip(g.get("Char.Vitals")),
            "status": clip(g.get("Char.Status")),
            "room": {k: clip(room.get(k)) for k in ("num", "name", "area", "environment", "exits") if k in room}
            or None,
        }
        other = sorted(k for k in g if k not in {"Room.Info", "Char.Vitals", "Char.Status"})
        if other:
            out["gmcp_other"] = [k[:60] for k in other[:20]] + ([f"... {len(other) - 20} more"] if len(other) > 20 else [])
        return {k: v for k, v in out.items() if v is not None}


def clip(obj: Any, depth: int = 3, items: int = 20, strlen: int = 200) -> Any:
    """Bound the size of server-controlled data before it reaches an agent."""
    if isinstance(obj, str):
        return obj[:strlen]
    if depth <= 0:
        return None
    if isinstance(obj, dict):
        return {str(k)[:60]: clip(v, depth - 1, items, strlen) for k, v in list(obj.items())[:items]}
    if isinstance(obj, list):
        return [clip(v, depth - 1, items, strlen) for v in obj[:items]]
    return obj


def _collapse_blank(lines: list[Line]) -> list[Line]:
    out: list[Line] = []
    for ln in lines:
        if ln.kind == "out" and not ln.text.strip() and out and not out[-1].text.strip():
            continue
        out.append(ln)
    return out
