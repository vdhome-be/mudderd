"""Build the small Testland area. Idempotent. Run with:

    evennia shell -c "exec(open('world/build_testland.py').read())"
"""

from evennia import create_object, search_object, search_tag

ROOMS = {
    "square": ("Village Square", "A dusty square with a dry fountain. Paths lead north and east."),
    "forest": ("Forest Edge", "Tall pines crowd the path. The square lies south; a trail goes deeper north."),
    "clearing": ("Mossy Clearing", "Soft moss and a fallen log. The forest edge is south."),
    "well": ("Old Well", "A crumbling stone well. A cold draft rises from it. The square is west."),
    "cellar": ("Well Bottom", "Wet stone and darkness. Light falls from above."),
}
EXITS = [
    ("square", "n", "forest"),
    ("forest", "s", "square"),
    ("forest", "n", "clearing"),
    ("clearing", "s", "forest"),
    ("square", "e", "well"),
    ("well", "w", "square"),
    ("well", "d", "cellar"),
    ("cellar", "u", "well"),
]
MOBS = [
    ("forest", "rat", "A mangy forest rat with yellow teeth.", (2, 6)),
    ("clearing", "boar", "A bristly boar, snorting.", (6, 14)),
    ("cellar", "spider", "A pale spider the size of a hand.", (4, 9)),
]


def room(key):
    found = search_tag(key, category="testland")
    if found:
        return found[0]
    name, desc = ROOMS[key]
    r = create_object("typeclasses.rooms.Room", key=name)
    r.tags.add(key, category="testland")
    r.db.desc = desc
    r.db.area = "Testland"
    return r


rooms = {k: room(k) for k in ROOMS}
for src, direction, dst in EXITS:
    if not any(ex.key == direction for ex in rooms[src].exits):
        create_object("typeclasses.exits.Exit", key=direction, location=rooms[src], destination=rooms[dst])
for where, key, desc, damage in MOBS:
    if not [o for o in rooms[where].contents if o.key == key]:
        mob = create_object("typeclasses.objects.Object", key=key, location=rooms[where])
        mob.db.desc, mob.db.mob, mob.db.damage = desc, True, damage

limbo = search_object("#2")[0]
limbo.db.area = "Limbo"
if not any(ex.key == "village" for ex in limbo.exits):
    create_object("typeclasses.exits.Exit", key="village", location=limbo, destination=rooms["square"])
    create_object("typeclasses.exits.Exit", key="limbo", location=rooms["square"], destination=limbo)

print("testland:", {k: r.id for k, r in rooms.items()})
