"""Tiny deterministic MUD over raw telnet with GMCP, for tests and zero-cost loop runs.

Run by hand: uv run python -m mudderd.fakemud 4000
"""

from __future__ import annotations

import asyncio
import json
import sys

IAC, SB, SE, WILL, WONT, DO, DONT = 255, 250, 240, 251, 252, 253, 254
GMCP = 201

ROOMS = {
    1: {"name": "Village Square", "exits": {"n": 2}, "desc": "A dusty square. A path leads north."},
    2: {"name": "Forest Edge", "exits": {"s": 1, "e": 3}, "desc": "Tall pines. A rat watches you. The square is south."},
    3: {"name": "Old Well", "exits": {"w": 2}, "desc": "A crumbling well. The forest is west."},
}
DIRS = {"north": "n", "south": "s", "east": "e", "west": "w", "n": "n", "s": "s", "e": "e", "w": "w"}


def gmcp(package: str, data: object) -> bytes:
    return bytes([IAC, SB, GMCP]) + f"{package} {json.dumps(data)}".encode() + bytes([IAC, SE])


class Conn:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, log: list) -> None:
        self.r, self.w, self.log = reader, writer, log
        self.room = 1
        self.hp = 100
        self.name: str | None = None
        self.gmcp_on = False

    def text(self, s: str) -> None:
        self.w.write(s.replace("\n", "\r\n").encode())

    def send_room(self) -> None:
        r = ROOMS[self.room]
        self.text(f"{r['name']}\n{r['desc']}\nExits: {', '.join(r['exits'])}\n")
        if self.gmcp_on:
            self.w.write(gmcp("Room.Info", {"num": self.room, "name": r["name"], "area": "Testland", "exits": r["exits"]}))
            self.w.write(gmcp("Char.Vitals", {"hp": str(self.hp), "maxhp": "100"}))

    def prompt(self) -> None:
        self.text(f"{self.hp}h> ")

    def command(self, line: str) -> bool:
        self.log.append(line)
        if self.name is None:
            self.name = line or "nobody"
            self.text(f"Welcome, {self.name}.\n")
            self.send_room()
        elif line in ("look", "l"):
            self.send_room()
        elif line in ("help", "commands", "?"):
            self.text("Commands: look, n, s, e, w, kill <target>, quit.\n")
        elif line in DIRS:
            to = ROOMS[self.room]["exits"].get(DIRS[line])
            if to is None:
                self.text("You cannot go that way.\n")
            else:
                self.room = to
                self.send_room()
        elif line == "kill rat" and self.room == 2:
            self.hp -= 7
            self.text("You kill the rat. It bit you once.\n")
            if self.gmcp_on:
                self.w.write(gmcp("Char.Vitals", {"hp": str(self.hp)}))
        elif line == "quit":
            self.text("Bye.\n")
            return False
        else:
            self.text(f"Huh? ({line})\n")
        self.prompt()
        return True

    async def run(self) -> None:
        self.w.write(bytes([IAC, WILL, GMCP]))
        self.text("FakeMUD\nWhat is your name? ")
        buf = bytearray()
        data = b""
        try:
            while True:
                chunk = await self.r.read(1024)
                if not chunk:
                    return
                data += chunk
                i = 0
                while i < len(data):
                    b = data[i]
                    if b == IAC:
                        if i + 1 >= len(data):
                            break
                        cmd = data[i + 1]
                        if cmd in (WILL, WONT, DO, DONT):
                            if i + 2 >= len(data):
                                break
                            if cmd == DO and data[i + 2] == GMCP:
                                self.gmcp_on = True
                            i += 3
                            continue
                        if cmd == SB:
                            end = data.find(bytes([IAC, SE]), i)
                            if end < 0:
                                break
                            payload = data[i + 2 : end]
                            if payload[:1] == bytes([GMCP]):
                                self.log.append("GMCP " + payload[1:].decode(errors="replace"))
                            i = end + 2
                            continue
                        i += 2
                        continue
                    if b == 10:
                        line = buf.decode(errors="replace").strip()
                        buf.clear()
                        if not self.command(line):
                            await self.w.drain()
                            self.w.close()
                            return
                    elif b != 13:
                        buf.append(b)
                    i += 1
                data = data[i:]
                await self.w.drain()
        except ConnectionError:
            return


async def start(port: int = 0, log: list | None = None) -> asyncio.Server:
    log = log if log is not None else []

    async def handler(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        await Conn(r, w, log).run()

    return await asyncio.start_server(handler, "127.0.0.1", port)


async def _main(port: int) -> None:
    srv = await start(port)
    print(f"fakemud on 127.0.0.1:{srv.sockets[0].getsockname()[1]}")
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    asyncio.run(_main(int(sys.argv[1]) if len(sys.argv) > 1 else 4000))
