"""Bring up the local Evennia test target (idempotent).

    uv run python up.py          # first run: credentials, migrate, start, build world, player
    uv run python up.py stop

Credentials are generated once into .local-credentials.json and .login (both gitignored);
`mud send --secret-file servers/evennia/.login` logs the harness in without showing the password.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GAME = HERE / "testgame"
CREDS_DIR = Path(os.environ.get("EVENNIA_CREDS_DIR", HERE))  # a shared volume in the Linux pod
CREDS = CREDS_DIR / ".local-credentials.json"
LOGIN = CREDS_DIR / ".login"


def evennia(*args: str, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    exe = Path(sys.executable).with_name("evennia.exe" if os.name == "nt" else "evennia")
    return subprocess.run([str(exe), *args], cwd=GAME, env=env or os.environ.copy(), check=check, text=True,
                          capture_output=True)


def write_private(path: Path, text: str) -> None:
    """Write a file that only its owner can read, from creation on (0600; a no-op mode on Windows)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(path, 0o600)


def creds() -> dict:
    if not CREDS.exists():
        d = {"superuser": "admin", "superuser_password": secrets.token_urlsafe(18),
             "player": "tester", "player_password": secrets.token_urlsafe(18)}
        # Local test-world accounts only (127.0.0.1, gitignored): never real credentials. Owner-only file.
        write_private(CREDS, json.dumps(d))
    d = json.loads(CREDS.read_text(encoding="utf-8"))
    write_private(LOGIN, f"connect {d['player']} {d['player_password']}\n")
    os.chmod(CREDS, 0o600)
    return d


SHELL_SETUP = """
exec(open('world/build_testland.py').read())
from typeclasses.accounts import Account
from evennia import search_account
import json
d = json.load(open(r'{creds}'))
if not search_account(d['player']):
    acct, errs = Account.create(username=d['player'], password=d['player_password'])
    print('player created' if acct else ('player errors: %s' % errs))
else:
    print('player exists')
"""


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="up.py", description="Local Evennia test world for mudderd (127.0.0.1:4100).")
    ap.add_argument("action", nargs="?", default="start", choices=["start", "stop", "status"],
                    help="start (default): credentials, database, world, player; stop; status")
    a = ap.parse_args()
    if a.action == "stop":
        print(evennia("stop", check=False).stdout[-300:])
        return
    if a.action == "status":
        r = evennia("status", check=False)
        print((r.stdout or r.stderr)[-400:])
        return
    d = creds()
    # A fresh clone or container lacks the git-ignored log folder and secret settings.
    (GAME / "server" / "logs").mkdir(parents=True, exist_ok=True)
    secret = GAME / "server" / "conf" / "secret_settings.py"
    if not secret.exists():
        secret.write_text(f'SECRET_KEY = "{secrets.token_urlsafe(48)}"\n', encoding="utf-8")
    env = os.environ.copy()
    env.update(EVENNIA_SUPERUSER_USERNAME=d["superuser"], EVENNIA_SUPERUSER_PASSWORD=d["superuser_password"],
               EVENNIA_SUPERUSER_EMAIL="admin@localhost")
    r = evennia("migrate", env=env)
    print("migrate ok")
    r = evennia("start", env=env, check=False)
    print(r.stdout[-400:], r.stderr[-400:])
    r = evennia("shell", "-c", SHELL_SETUP.format(creds=CREDS), env=env, check=False)
    print(r.stdout[-600:], r.stderr[-600:])
    print("telnet: 127.0.0.1:4100  (exit 'village' from Limbo leads to Testland)")


if __name__ == "__main__":
    main()
