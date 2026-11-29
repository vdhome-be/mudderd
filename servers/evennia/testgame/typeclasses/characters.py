"""
Characters

The Character pushes IRE-style GMCP (Room.Info, Char.Vitals, Char.Status) so the
mudderd harness sees the same shapes it would see on Achaea.
"""

from evennia.objects.objects import DefaultCharacter

from .objects import ObjectParent


class Character(ObjectParent, DefaultCharacter):
    def at_object_creation(self):
        super().at_object_creation()
        self.db.hp = 100
        self.db.maxhp = 100
        self.db.kills = 0

    # -- GMCP pushes ---------------------------------------------------
    def gmcp_room(self):
        room = self.location
        if not room:
            return
        exits = {ex.key: ex.destination.id for ex in room.exits if ex.destination}
        self.msg(
            room_info=(
                [],
                {
                    "num": room.id,
                    "name": room.key,
                    "area": room.db.area or "Testland",
                    "environment": room.db.environment or "outdoors",
                    "exits": exits,
                },
            )
        )

    def gmcp_vitals(self):
        hp = self.db.hp if self.db.hp is not None else 100
        maxhp = self.db.maxhp or 100
        # IRE sends numbers as strings; mimic that.
        self.msg(char_vitals=([], {"hp": str(hp), "maxhp": str(maxhp)}))

    def gmcp_status(self):
        self.msg(char_status=([], {"name": self.key, "kills": str(self.db.kills or 0)}))

    def gmcp_all(self):
        self.gmcp_status()
        self.gmcp_vitals()
        self.gmcp_room()

    # -- hooks ---------------------------------------------------------
    def at_post_puppet(self, **kwargs):
        super().at_post_puppet(**kwargs)
        if self.db.hp is None:
            self.db.hp, self.db.maxhp, self.db.kills = 100, 100, 0
        self.gmcp_all()

    def at_post_move(self, source_location, move_type="move", **kwargs):
        super().at_post_move(source_location, move_type=move_type, **kwargs)
        self.gmcp_room()
