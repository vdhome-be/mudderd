"""Minimal game loop for the mudderd test target: kill, rest, vitals."""

import random

from evennia import Command
from evennia.utils import delay

RESPAWN_SECONDS = 20


def _respawn(key, desc, location_id, damage):
    from evennia import create_object, search_object

    loc = search_object(f"#{location_id}")
    if loc:
        mob = create_object("typeclasses.objects.Object", key=key, location=loc[0])
        mob.db.desc = desc
        mob.db.mob = True
        mob.db.damage = damage
        loc[0].msg_contents(f"A {key} scurries in.")


class CmdKill(Command):
    """
    Attack a creature.

    Usage:
      kill <target>
    """

    key = "kill"
    aliases = ["attack"]
    locks = "cmd:all()"

    def func(self):
        caller = self.caller
        if not self.args.strip():
            caller.msg("Kill what?")
            return
        target = caller.search(self.args.strip())
        if not target:
            return
        if not target.db.mob:
            caller.msg(f"You cannot attack {target.key}.")
            return
        lo, hi = target.db.damage or (1, 5)
        dmg = random.randint(lo, hi)
        caller.db.hp = max(1, (caller.db.hp or 100) - dmg)
        caller.db.kills = (caller.db.kills or 0) + 1
        caller.msg(f"You kill the {target.key}. It hurt you for {dmg} damage.")
        caller.location.msg_contents(f"{caller.key} kills the {target.key}.", exclude=caller)
        delay(RESPAWN_SECONDS, _respawn, target.key, target.db.desc, caller.location.id, target.db.damage)
        target.delete()
        caller.gmcp_vitals()
        caller.gmcp_status()


class CmdRest(Command):
    """
    Rest to recover health.

    Usage:
      rest
    """

    key = "rest"
    locks = "cmd:all()"

    def func(self):
        caller = self.caller
        maxhp = caller.db.maxhp or 100
        caller.db.hp = min(maxhp, (caller.db.hp or 100) + 25)
        caller.msg(f"You rest. Health {caller.db.hp}/{maxhp}.")
        caller.gmcp_vitals()


class CmdVitals(Command):
    """
    Show health and kills.

    Usage:
      vitals
    """

    key = "vitals"
    aliases = ["hp", "score"]
    locks = "cmd:all()"

    def func(self):
        c = self.caller
        c.msg(f"Health {c.db.hp}/{c.db.maxhp}. Kills: {c.db.kills or 0}.")
        c.gmcp_all()
