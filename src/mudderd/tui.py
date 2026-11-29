"""`mud tui`: the terminal co-pilot. One window for the human side of a session.

    +-------------------------------------------------------------------+
    | status: room, exits, HP/MP bars, balance, mode, pending proposals |
    +-------------------------------------------+-----------------------+
    | game text (prompt lines folded away)      | agent proposals (y/n) |
    |                                           +-----------------------+
    |                                           | event log             |
    +-------------------------------------------+-----------------------+
    | > input: game commands, /y <id>, /n <id>, /q                      |
    +-------------------------------------------------------------------+

A thin client of the daemon's control port, like `mud watch`: it never talks to the MUD directly.
Install with the extra: `pip install "mudderd[tui]"` (or `uv sync --extra tui` in a checkout).
"""

from __future__ import annotations

import re
import time
from typing import Any

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Footer, Input, Label, ListItem, ListView, RichLog, Static

from .control import NoSession, call, load
from .monitor import render_event, visible

# Prompt lines that repeat after every message carry what the status bar already shows: fold them away.
# IRE style "353h, 381m, 615e, 585w ex-" and simple "100h> " prompts.
PROMPT_RE = re.compile(r"^\s*\d+h(?:[,>]|\s*$)")
# The prompt part only: a prompt without a newline can carry the next message on the same line.
PROMPT_PREFIX = re.compile(r"^\s*\d+h(?:, \d+m)?(?:, \d+e)?(?:, \d+w)?(?: [a-z-]+(?= |$))?(?:>)?\s*")
IDLE_WARN_S = 15 * 60  # many MUDs log idle players out; say so long before
POLL_S = 0.5


def safe(text: Any) -> str:
    """Game text is untrusted: show control characters, never execute them."""
    return "".join(c if c.isprintable() else f"\\x{ord(c):02x}" for c in str(text))


def fold_prompt(text: str) -> str | None:
    """Drop a repeating prompt; keep any message that arrived on the same line. None: nothing left to show."""
    if not PROMPT_RE.match(text):
        return text
    rest = PROMPT_PREFIX.sub("", text, count=1)
    return rest if rest.strip() else None


def idle_text(seconds: float) -> Text:
    m = int(seconds // 60)
    if seconds < 60:
        return Text("")
    style = "bold red" if seconds >= IDLE_WARN_S else "dim"
    note = "  (no game output for a while: the game may log you out)" if seconds >= IDLE_WARN_S else ""
    return Text(f"   idle {m}m{note}", style=style)


def bar(cur: Any, mx: Any, width: int = 10) -> Text:
    try:
        c, m = int(cur), max(1, int(mx))
    except (TypeError, ValueError):
        return Text("?")
    filled = max(0, min(width, round(width * c / m)))
    colour = "green" if c / m > 0.6 else "yellow" if c / m > 0.3 else "red"
    return Text("#" * filled, style=colour) + Text("." * (width - filled), style="dim") + Text(f" {c}/{m}")


def status_text(st: dict[str, Any], mode: str, idle_s: float = 0.0) -> Text:
    room = st.get("room") or {}
    vit = st.get("vitals") or {}
    t = Text()
    t.append(" UP " if st.get("connected") else " DOWN ", style="bold black on green" if st.get("connected") else "bold white on red")
    t.append(f"  {safe(room.get('name') or '?')}", style="bold")
    exits = room.get("exits") or {}
    if isinstance(exits, dict) and exits:
        t.append(f"  exits: {safe(' '.join(map(str, exits)))}", style="cyan")
    t.append("\n HP ")
    t.append_text(bar(vit.get("hp"), vit.get("maxhp")))
    if "mp" in vit:
        t.append("   MP ")
        t.append_text(bar(vit.get("mp"), vit.get("maxmp")))
    flags = []
    if vit.get("bal") is not None:
        flags.append("bal" if str(vit.get("bal")) == "1" else "-bal")
    if vit.get("eq") is not None:
        flags.append("eq" if str(vit.get("eq")) == "1" else "-eq")
    if flags:
        t.append("   " + " ".join(flags), style="magenta")
    t.append(f"   mode {mode}", style="yellow" if mode == "advise" else "dim")
    t.append_text(idle_text(idle_s))
    pend = st.get("pending") or 0
    if pend:
        t.append(f"   {pend} proposal(s) waiting: select one, Ctrl+Y / Ctrl+N", style="bold yellow")
    return t


class SecretScreen(ModalScreen[str]):
    """Masked prompt: the text goes out with secret=true, so it is redacted in logs, events and echoes."""

    BINDINGS = [Binding("escape", "dismiss('')", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(id="secret"):
            yield Label("Password or other secret (masked; Esc cancels):")
            yield Input(password=True, id="secret-input")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)


class MudderTUI(App):
    TITLE = "Mudder"
    CSS = """
    #status { height: 2; background: $panel; }
    #main { height: 1fr; }
    #game { width: 3fr; border: round $primary; }
    #side { width: 2fr; }
    #proposals { height: 1fr; border: round $warning; }
    #events { height: 2fr; border: round $secondary; }
    #cmd { dock: bottom; }
    #secret { width: 60; height: 7; border: thick $warning; background: $surface; padding: 1; align: center middle; }
    SecretScreen { align: center middle; }
    """
    BINDINGS = [
        Binding("ctrl+y", "approve", "Approve selected"),
        Binding("ctrl+n", "reject", "Reject selected"),
        Binding("f2", "secret", "Send password"),
        Binding("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self, name: str = "default", backlog: int = 60) -> None:
        super().__init__()
        self.session = name
        self.backlog = backlog
        self.since_line = 0
        self.since_event = 0
        self.mode = "?"
        self.shown: list[int] = []
        self.last_output = time.monotonic()

    def compose(self) -> ComposeResult:
        yield Static(id="status")
        with Horizontal(id="main"):
            yield RichLog(id="game", wrap=True, markup=False, highlight=False)
            with Vertical(id="side"):
                yield ListView(id="proposals")
                yield RichLog(id="events", wrap=True, markup=False)
        yield Input(placeholder="game command  |  /y <id>  /n <id>  /q  |  F2: password", id="cmd")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#game", RichLog).border_title = "game"
        self.query_one("#proposals", ListView).border_title = "agent proposals"
        self.query_one("#events", RichLog).border_title = "events"
        try:
            info = load(self.session)
            self.mode = info.get("mode", "?")
            self.sub_title = f"{info.get('host')}:{info.get('mud_port')}  session {self.session!r}"
            last = call(self.session, "read", since=0, limit=1)["last_seq"]
            self.since_line = max(0, last - self.backlog)
            last_ev = call(self.session, "events", since=0, limit=1)["last_id"]
            self.since_event = max(0, last_ev - self.backlog)
        except NoSession as exc:
            self.query_one("#status", Static).update(Text(f" {exc}", style="bold red"))
            return
        self.query_one("#cmd", Input).focus()
        self.set_interval(POLL_S, self.poll)

    # -- polling (a worker thread: the control port is blocking I/O) -------
    @work(thread=True, exclusive=True)
    def poll(self) -> None:
        try:
            r = call(self.session, "read", since=self.since_line, limit=300)
            ev = call(self.session, "events", since=self.since_event, limit=300)
            st = call(self.session, "state")
            pend = call(self.session, "pending")
        except NoSession as exc:
            self.call_from_thread(self.query_one("#status", Static).update, Text(f" {exc}", style="bold red"))
            return
        self.call_from_thread(self.apply, r, ev, st, pend)

    def apply(self, r: dict, ev: dict, st: dict, pend: dict) -> None:
        game = self.query_one("#game", RichLog)
        for ln in r.get("lines", []):
            text = ln["text"]
            if ln["kind"] == "out":
                self.last_output = time.monotonic()
                folded = fold_prompt(text)
                if folded is None:
                    continue
                text = folded
            prefix = {"in": "> ", "sys": "# "}.get(ln["kind"], "")
            style = {"in": "bold cyan", "sys": "dim italic"}.get(ln["kind"], "")
            game.write(Text(prefix + safe(text), style=style))
        self.since_line = r.get("last_seq", self.since_line)
        log = self.query_one("#events", RichLog)
        for e in ev.get("events", []):
            if visible(e, "actions"):
                log.write(Text(render_event(e, safe)))
        self.since_event = ev.get("last_id", self.since_event)
        self.mode = st.get("mode", self.mode)
        self.query_one("#status", Static).update(status_text(st, self.mode, time.monotonic() - self.last_output))
        self.show_proposals(pend.get("pending", []))

    def show_proposals(self, pending: list[dict]) -> None:
        ids = [p["id"] for p in pending]
        if ids == self.shown:
            return
        lv = self.query_one("#proposals", ListView)
        lv.clear()
        for p in pending:
            why = f"  ({safe(p.get('reason', ''))})" if p.get("reason") else ""
            gate = "  [from game text]" if p.get("gate") else ""
            item = ListItem(Label(Text(f"#{p['id']} {safe(p['cmd'])}{why}{gate}")))
            item.proposal_id = p["id"]  # type: ignore[attr-defined]
            lv.append(item)
        self.shown = ids
        if pending:
            lv.index = len(pending) - 1

    # -- human actions ----------------------------------------------------
    def selected_id(self) -> int | None:
        lv = self.query_one("#proposals", ListView)
        item = lv.highlighted_child
        return getattr(item, "proposal_id", None) if item is not None else None

    def action_approve(self) -> None:
        pid = self.selected_id()
        if pid is None:
            self.notify("No proposal selected.", severity="warning")
            return
        self.human("approve", id=pid)

    def action_reject(self) -> None:
        pid = self.selected_id()
        if pid is None:
            self.notify("No proposal selected.", severity="warning")
            return
        self.human("reject", id=pid)

    def action_secret(self) -> None:
        def sent(value: str | None) -> None:
            if value:
                self.human("send", cmd=value, secret=True)

        self.push_screen(SecretScreen(), sent)

    @work(thread=True)
    def human(self, op: str, **args: Any) -> None:
        try:
            r = call(self.session, op, **args)
        except NoSession as exc:
            r = {"error": str(exc)}
        if "error" in r:
            self.call_from_thread(self.notify, safe(r["error"]), severity="error")
        else:
            self.shown = []  # force the proposal list to refresh

    def on_input_submitted(self, event: Input.Submitted) -> None:
        text = event.value
        event.input.value = ""
        word, _, rest = text.strip().partition(" ")
        if word == "/q":
            self.exit()
        elif word in ("/y", "/n") and rest.strip().isdigit():
            self.human("approve" if word == "/y" else "reject", id=int(rest))
        elif word in ("/y", "/n"):
            self.notify("Give the proposal id: /y 3 or /n 3 (or select it and press Ctrl+Y / Ctrl+N).")
        elif text:
            self.human("send", cmd=text)


def run(name: str = "default") -> None:
    MudderTUI(name).run()
