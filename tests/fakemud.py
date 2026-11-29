"""Back-compat shim: the fake MUD lives in the package so the canary can use it."""
from mudderd.fakemud import *  # noqa: F401,F403
from mudderd.fakemud import start  # noqa: F401
