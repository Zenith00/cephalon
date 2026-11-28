"""D&D 2024 monster math.

Typical notebook / REPL use::

    from dndmath import load_monsters
    monsters = load_monsters("dnd_2024_maths.json")
    df = monsters_frame(monsters)
"""

from dndmath.data import load_monsters
from dndmath.model import Attack, Monster
from dndmath.frames import attacks_frame, monsters_frame

__all__ = ["load_monsters", "Attack", "Monster", "attacks_frame", "monsters_frame"]
