from dataclasses import dataclass, field
import random

from entities.base_entity import NPC
from entities.town_npcs import OwlbearCub, TownNPC, Innkeeper, Shopkeeper, Townsfolk, Blacksmith, Priest
from entities.monster import GiantRat, Goblin, Skeleton, Wolf, Orc, GoblinArcher, Cultist
from entities.companions import RACE_CLASS_VISUALS, FIGHTER, RANGER, ROGUE, WIZARD, CLERIC
from items.items import Chest, Book, IndoorChest, OutdoorChest, LockedChest, CampfireKit, BOOKS_CONTENT_ROOT, generate_random_loot, generate_locked_loot, get_book, clone_item, claim_unique_item

from world.tile import (
    ground, grass, road, tall_grass, wall, tavern_floor, floor, bar_counter_two, bar_counter_three, bar_counter_four, 
    table, crate, tavern_barrel_two, altar, door, forge, anvil, shelf, bed, hay, bar_counter, bar_counter_five, bar_counter_six,
    shelf_three, bar_counter, shelf_two, tavern_barrel, tavern_crate, cob_web, wood_plank, tavern_floor, ladder, tavern_cobweb,
    window, flower_field, meadow, barrel, tent, campfire, giant_tree, fence, fence_gate, banner, washed_boat, sail_left, sail, 
    sail_right, overworld_cobweb, dragon_skull, dragon_skeleton, dragon_tail, tree, mountain, cob_web,
    ritual_circle, gravestone, gravestone_two, gravestone_three, rubble, dungeon_entrance, cauldron, dungeon_pillar, torch, quest_board,
    bones, dead_forest, forge, anvil, pond, reeds, overworld_cauldron, overworld_two_crates, overworld_three_barrels, 
)


@dataclass(frozen=True)
class StructureBlueprint:
    key: str
    name: str
    tile_map: tuple[str, ...]
    char_map: dict[str, object]
    default_tile: object = ground
    walkable_chars: frozenset[str] = field(default_factory=frozenset)
    description: str = ""
    # Maps a tile_map char to an NPC factory `(x, y) -> NPC`, letting a
    # blueprint declare its own population directly in the ASCII art
    # (e.g. 'A' for an innkeeper) instead of NPCs being placed afterwards.
    npc_map: dict[str, object] = field(default_factory=dict)
    # Maps a tile_map char to a Monster factory `(x, y) -> Monster`, the
    # monster equivalent of npc_map above. Lets a blueprint declare a
    # squatter or guardian baked directly into its ASCII art (e.g. 'r'
    # for a giant rat nesting in an abandoned cabin) instead of monsters
    # being spawned separately by whatever encounter/room system placed
    # the building.
    monster_map: dict[str, object] = field(default_factory=dict)
    # Maps a tile_map char to an Item factory `(x, y) -> Item`, the item
    # equivalent of npc_map/monster_map above. Used for chests (see
    # _spawn_indoor_chest()/_spawn_locked_chest() below) and for placing a
    # specific book (see _spawn_book() below), letting a blueprint bake a
    # stash -- or a book on a shelf -- directly into its ASCII art (e.g.
    # 'c' for a chest tucked in a watchtower storeroom) instead of items
    # being placed separately by whatever system placed the building.
    item_map: dict[str, object] = field(default_factory=dict)
    # Tile a destructible tile in this structure's footprint turns into
    # once destroyed (e.g. tavern_cobweb -> tavern_floor), instead of
    # game.py's destroy_tile() falling back to the bare overworld/dungeon
    # default (ground/floor). None keeps that fallback behavior.
    destroyed_tile: object = None


def build_blueprint(key, name, tile_map, char_map, default_tile=ground, walkable_chars=None, description="", npc_map=None, monster_map=None, item_map=None, destroyed_tile=None):
    return StructureBlueprint(
        key=key,
        name=name,
        tile_map=tuple(tile_map),
        char_map=dict(char_map),
        default_tile=default_tile,
        walkable_chars=frozenset(walkable_chars or ()),
        description=description,
        npc_map=dict(npc_map or {}),
        monster_map=dict(monster_map or {}),
        item_map=dict(item_map or {}),
        destroyed_tile=destroyed_tile,
    )


# NPC factories used by blueprint npc_map entries below. Each takes (x, y)
# and returns an NPC instance, matching the signature place_structure calls.
def _spawn_innkeeper(x, y):
    return Innkeeper(x, y)


def _spawn_shopkeeper(x, y):
    return Shopkeeper(x, y)

def _spawn_owlbear_cub(x, y):
    return OwlbearCub(x, y)

def _spawn_villager(x, y):
    return Townsfolk(x, y)

def _spawn_cultist(x, y):
    return Cultist(x, y)

def _spawn_blacksmith(x, y):
    return Blacksmith(x, y)

def _spawn_priest(x, y):
    return Priest(x, y)


#: Odds that a tavern patron spawns as a race+class adventurer worth
#: recruiting rather than a plain villager. Kept low so a tavern still
#: mostly reads as an ordinary room full of ordinary tavern-goers, with
#: a recruitable adventurer only turning up in it every so often.
TAVERN_PATRON_ADVENTURER_CHANCE = 0.5

#: Level a rolled adventurer patron is treated as, both for their own
#: pre-recruit HP (below) and for the CombatCompanion they become on
#: recruiting (see game.py's recruit_combat_companion(), which now reads
#: this same `.level` back off the patron instead of defaulting to 6) --
#: a "journeyman, not a hero" only holds if the patron's toughness in
#: the tavern and once hired are actually the same level, not two
#: unrelated numbers that happen to both sound low.
TAVERN_PATRON_LEVEL = 6

#: class name -> CompanionClass, the same pairing game.py's own
#: COMPANION_CLASSES dict uses -- kept as a local copy here rather than
#: importing that dict, since it lives on the Game class and would pull
#: in all of game.py just to look up a hit_die. Used by
#: _spawn_tavern_patron() to give a rolled adventurer real HP instead of
#: whatever NPC's own bare-villager default is.
_ADVENTURER_CLASSES_BY_NAME = {
    companion_class.name: companion_class
    for companion_class in (FIGHTER, RANGER, ROGUE, WIZARD, CLERIC)
}


def _spawn_tavern_patron(x, y):
    """
    A tavern patron. Most of the time this is just a plain villager --
    same as any other Townsfolk in town -- so a tavern doesn't read as
    wall-to-wall hired swords. TAVERN_PATRON_ADVENTURER_CHANCE of the
    time it's instead visually a race+class adventurer, drawn from
    entities/companions.py's RACE_CLASS_VISUALS (the same table
    game.py's character creation uses for the player's own sprite),
    marking them as someone actually worth recruiting.

    Either way this is still a Townsfolk underneath (dialogue,
    wandering/socializing schedule, everything else about them is
    unchanged) -- only the sprite, and whether `visual_race`/
    `visual_class` get stashed on it, differ.

    `visual_race`/`visual_class` are stashed on the NPC so a future
    recruiting interaction (see game.py's recruit_combat_companion(),
    which already accepts a race + CompanionClass pair) can read back
    which race/class this patron's sprite represents, rather than the
    choice only existing as a char/color pair that gets thrown away.

    They also get modest combat stats (`attack_power`, `proficiency_
    bonus`, `armor_class`, `hp`/`max_hp`) that a plain villager never
    needs -- looking like an adventurer is also what TownNPC.
    _is_adventurer() checks to decide that this patron fights back (see
    town_npcs.py's "-- alert / fear --" section) instead of fleeing when
    a monster wanders into town, and TownNPC.attack() needs those fields
    to actually swing.
    """
    patron = Townsfolk(x, y)

    if random.random() >= TAVERN_PATRON_ADVENTURER_CHANCE:
        return patron

    race, class_name = random.choice(list(RACE_CLASS_VISUALS.keys()))
    char, color = RACE_CLASS_VISUALS[(race, class_name)]

    patron.char = char
    patron.color = color
    patron.visual_race = race
    patron.visual_class = class_name

    # A journeyman-level fighter, not a hero -- enough to hold their own
    # against a single stray monster, not to solo a warband. Deliberately
    # not scaled to the player's own level: a tavern patron's toughness
    # shouldn't quietly track the player's progression.
    patron.attack_power = 1
    patron.proficiency_bonus = 1
    patron.armor_class = 13
    patron.level = TAVERN_PATRON_LEVEL

    # HP drawn from the same class data a recruited companion uses (see
    # CombatCompanion._recalculate_stats() in entities/companions.py),
    # computed at TAVERN_PATRON_LEVEL with that exact formula (hit_die +
    # constitution modifier, plus one average-roll-and-modifier step per
    # level past 1) rather than NPC's own bare-villager hp default --
    # so an adventurer patron can actually take a hit or two before
    # _is_adventurer() sends them into melee, and so their HP matches
    # what they'll have the instant they're recruited at this same
    # level. Falls back to the plain villager default if this class/race
    # pairing has no matching CompanionClass yet (see RACE_CLASS_VISUALS'
    # docstring on Ranger's own entry).
    companion_class = _ADVENTURER_CLASSES_BY_NAME.get(class_name)
    if companion_class is not None:
        con_modifier = (companion_class.ability_scores["constitution"] - 10) // 2
        average_roll = (companion_class.hit_die // 2) + 1
        max_hp = companion_class.hit_die + con_modifier
        if TAVERN_PATRON_LEVEL > 1:
            max_hp += (TAVERN_PATRON_LEVEL - 1) * (average_roll + con_modifier)
        patron.max_hp = max(1, max_hp)
        patron.hp = patron.max_hp

    return patron


# Monster factories used by blueprint monster_map entries below -- the
# monster equivalent of the NPC factories above. Each takes (x, y) and
# returns a Monster instance, matching the same `(x, y) -> entity`
# signature npc_map factories use, so npcs_for_placement() and
# monsters_for_placement() can share the exact same char-in-ASCII-art
# spawning logic (see _spawns_from_entity_map()).
def _spawn_giant_rat(x, y):
    return GiantRat(x, y)


def _spawn_goblin(x, y):
    return Goblin(x, y)

def _spawn_goblin_archer(x, y):
    return GoblinArcher(x, y)

def _spawn_orc(x, y):
    return Orc(x, y)

def _spawn_skeleton(x, y):
    return Skeleton(x, y)


def _spawn_wolf(x, y):
    return Wolf(x, y)


#: level_number handed to items.py's generate_random_loot()/
#: generate_locked_loot() for chests placed via a blueprint's item_map.
#: Overworld town/landmark structures have no dungeon "depth" to scale
#: loot against, so this is a fixed, deliberately modest level -- these
#: chests should read as a bit of stashed loot tucked in a building, not
#: compete with what an actual dungeon floor hands out.
OVERWORLD_CHEST_LOOT_LEVEL = 1


# Item factories used by blueprint item_map entries below -- the item
# equivalent of the NPC/monster factories above. Each takes (x, y) and
# returns an Item instance, matching the same `(x, y) -> entity`
# signature npc_map/monster_map factories use, so items_for_placement()
# can share the exact same char-in-ASCII-art spawning logic
# (_spawns_from_entity_map()) as npcs_for_placement()/
# monsters_for_placement().
def _spawn_indoor_chest(x, y):
    """A plain, unlocked chest with tier-1-weighted loot -- see items.py's
    generate_random_loot(). Reads as a bit of stashed gear rather than a
    guaranteed reward: generate_random_loot() itself has a ~20% chance of
    coming up empty."""
    return IndoorChest(x, y, contents=generate_random_loot(OVERWORLD_CHEST_LOOT_LEVEL))

def _spawn_outdoor_chest(x, y):
    """A plain, unlocked chest with tier-1-weighted loot -- see items.py's
    generate_random_loot(). Reads as a bit of stashed gear rather than a
    guaranteed reward: generate_random_loot() itself has a ~20% chance of
    coming up empty."""
    return OutdoorChest(x, y, contents=generate_random_loot(OVERWORLD_CHEST_LOOT_LEVEL))

def _spawn_locked_chest(x, y):
    """A locked chest -- see items.py's generate_locked_loot(), which never
    rolls empty and leans toward better loot than a plain chest, rewarding
    the Thieves' Tools + DC check (or a smashed-open gamble, see game.py's
    _handle_smash_chest()) it takes to get into one."""
    return LockedChest(x, y, contents=generate_locked_loot(OVERWORLD_CHEST_LOOT_LEVEL))


def _spawn_book(book_id):
    """Build an item_map factory that places a clone of a specific loaded
    book (see items.py's get_book()/load_books()) at that char's spot in a
    blueprint's ASCII art -- the book equivalent of _spawn_indoor_chest()/
    _spawn_locked_chest() above. Usage: item_map={"j": _spawn_book("some_book_id")}.

    Returns None if `book_id` isn't a loaded book, which
    _spawns_from_entity_map() below skips -- a typo'd id shouldn't crash
    structure placement."""
    def spawn(x, y):
        template = get_book(book_id)
        if template is None:
            return None
        book = claim_unique_item(template)
        if book is None:
            return None
        book.x, book.y = x, y
        return book
    return spawn

def _spawn_campfire_kit(x, y):
    """A campfire kit for an abandoned campsite."""
    campfire_kit = CampfireKit()
    campfire_kit.x, campfire_kit.y = x, y
    return campfire_kit


STRUCTURE_BLUEPRINTS = {
    "witch_hut": build_blueprint(
        "witch_hut",
        "Witch Hut",
        [
            "#####",
            "#sts#",
            "#.c.#",
            "#...#",
            "##+##",
        ],
        {"#": wall, ".": tavern_floor, "+": door, "c": cauldron, "s": shelf, "t": table},
        walkable_chars={".", "+"},
        description="A crooked hut for swamp witches.",
    ),

    "windmill": build_blueprint(
        "windmill",
        "Windmill",
        [
            "         ",
            "  ##+##  ",
            "  #...#  ",
            "  w...w  ",
            "  #...#  ",
            "  ##w##  ",
            " <sssss> ",
            "         ",
        ],
        {"#": wall, ".": tavern_floor, "+": door, "<": sail_left, "s": sail, ">": sail_right, "w": window},
        walkable_chars={".", "+"},
        description="A windmill for grinding grain.",
    ),

    "small_cabin": build_blueprint(
        "small_cabin",
        "Cabin",
        [
            "        ",
            " ##ww## ",
            " #bs.*# ",
            " wcp.tw ",
            " #*.*p# ",
            " ##w+## ",
            "        ",
        ],
        {"#": wall, "w": window, "*": tavern_cobweb, "p": wood_plank, ".": tavern_floor, "V": tavern_floor, "c": tavern_floor, "+": door, "b": bed, "t": table, "s": shelf},
        walkable_chars={".", "V", "c", "+"},
        description="A simple frontier cabin.",
        npc_map={"V": _spawn_villager},
        # "s" (shelf) also places a book -- swap "cabin_journal" for a real
        # content/books/*.json id; see _spawn_book() above.
        item_map={"c": _spawn_indoor_chest, "s": _spawn_book("cabin_journal")},
        destroyed_tile=tavern_floor,
    ),
    
    "watch_tower": build_blueprint(
        "watch_tower",
        "Empty Watchtower",
        [
            "         ",
            "  ##w##  ",
            " ##t*t## ",
            " #p...l# ",
            " +..===w ",
            " #.*p.b# ",
            " ##bcb## ",
            "  ##w##  ",
            "         ",
        ],
        {"#": wall, "w": window, ".": tavern_floor, "l": ladder, "+": door, "b": bed, "t": table, "*": tavern_cobweb, "p": wood_plank, "c": tavern_crate, "b": tavern_barrel, "=": bar_counter},
        walkable_chars={".", "c", "+"},
        description="A defensive tower on a hilltop.",
        item_map={"c": _spawn_indoor_chest},
        destroyed_tile=tavern_floor,
    ),

    "ruined_church": build_blueprint(
        "ruined_church",
        "Ruined Church",
        [
            "                 ",
            "     #######     ",
            "    ##l..;l##    ",
            "    w.*.E..;w    ",
            "    #.#####.#    ",
            " ####.p.&.p.#### ",
            " #kb#..C.C...*.# ",
            " #b.+...r...p..+ ",
            " #bk#..C.C.....# ",
            " ####bp...pb#### ",    
            "    #.......#    ",
            " g  w.p...p.w  g ",
            "    #*......#    ",
            " G  w.p...p.w  g ",
            "    #......*#    ",
            " g  w.p...p.w  G ",
            "    #.......#    ",
            " G  ##w#+#w##  G ",
            "                 ",
        ],
        {
            "#": wall, "w": window, "+": door, ".": floor, "&": altar, "B": banner,
            "%": rubble, "*": overworld_cobweb, "g": gravestone, "G": gravestone_two, "*": cob_web,
            "h": gravestone_three, "r": ritual_circle, "E": dungeon_entrance, "l": ladder, "p": dungeon_pillar, ";": bones, "k": crate, "b": barrel
        },
        walkable_chars={".", "%", "+", "E"},
        description="A collapsed church whose congregation never left.",
        npc_map={"C": _spawn_cultist},
        destroyed_tile=floor,
    ),

    "sunken_temple": build_blueprint(
        "sunken_temple",
        "Sunken Temple",
        [
            "             ",
            "wwwwwwwwwwwww",
            "wwr       rww",
            "ww #%###%# ww",
            "ww #p...p# ww",
            "wwr#.....% ww",
            "ww #..E..# ww",
            "ww %.....#rww",
            "ww #p...p# ww",
            "ww ###.### ww",
            "wwr       rww",
            "             ",
            "             ",
        ],
        {
            "w": pond, "r": reeds, "#": wall, ".": floor, "%": rubble, "p": dungeon_pillar, "E": dungeon_entrance,
        },
        walkable_chars={".", "%", "E", " ", "r"},
        description="A ruined ziggurat sinking into a stagnant pool.",
        destroyed_tile=ground,
    ),

    "orc_stronghold": build_blueprint(
        "orc_stronghold",
        "Orc Stronghold",
        [
            "      ffffffffff           ",
            "   ffff  t Ot  ff          ",
            "   fB          Bf          ",
            "   f  ########  g          ",
            "  ff  #Ek.F.k#  f          ",
            "  f   #bk..A.#  ff         ",
            "  f   #......#   fff       ",
            "  f   #.B...b# t   ff      ",
            "  g   ###++###      ffff   ",
            "  f     O        t      ff ",
            "  fO         B         t f ",
            "  fffgfff       O        f ",
            " ff     fff      #####   f ",
            " f O  t   ffff   #kkb#  ff ",
            " f t     t   ff  #bbk#  f  ",
            " f    B     t f  #k.b#  f  ",
            " f  t         g  ##+##  f  ",
            " fff  Ot  t   f    O    f  ",
            "   ffffffff   fB     B ff  ",
            "          ffffffffgfffff   ",
        ],
        {
            "#": wall, ".": floor, "+": door, "M": mountain, "E": dungeon_entrance, "F": forge, "t": tent,
            "A": anvil, "k": crate, "b": barrel, "B": banner, ";": bones, "f": fence, "g": fence_gate,
            "O": ground,
        },
        walkable_chars={".", "+", "E", ";"},
        description="A walled orc war-camp built against the mountainside.",
        npc_map={"O": _spawn_orc},
        destroyed_tile=ground,
    ),

    "spider_nest": build_blueprint(
        "spider_nest",
        "Spider Nest",
        [
            "*         d  ",
            "  d MMM *    ",
            "   MMMMMM *  ",
            " * MMMMMMM d ",
            "  MMMMMMMMMM ",
            "dMMMMMMMMMMMM",
            " MMM  E  MMMM",
            "*MMd*  ;  *dM",
            "MM *     *   ",
            "M d    ;    d",
            "     *   *   ",
            "         MMM ",
            " *  d   MM*  ",
            "       MMM  M",
            " d    * M    ",
        ],
        {
            "M": mountain, "E": dungeon_entrance, "*": overworld_cobweb, "d": dead_forest, ";": bones,
        },
        walkable_chars={" ", "E", ";", "d"},
        description="A rocky mound wrapped in webbing, ringed by dead trees.",
        destroyed_tile=ground,
    ),

    "ancient_tomb": build_blueprint(
        "ancient_tomb",
        "Ancient Tomb",
        [
            "           ",
            "  #######  ",
            "  #*.*.*#  ",
            "  w.p.p.w  ",
            "  #..E.*#  ",
            "  w.p.p.w  ",
            "  #*..*.#  ",
            "  #i#+#i#  ",
            "           ",
            "  h  G  h  ",
            "           ",
            "  h  G  G  ",
            "           ",
        ],
        {
            "#": wall, ".": floor, "+": door, "*": cob_web, "p": dungeon_pillar, "i": torch,
            ";": bones, "h": gravestone_three, "G": gravestone_two, "E": dungeon_entrance, "w": window,
        },
        walkable_chars={".", "+", "E", ";"},
        description="A sealed barrow-house whose dead do not rest.",
        destroyed_tile=ground,
    ),

    "goblin_hideout": build_blueprint(
        "goblin_hideout",
        "Goblin Hideout",
        [
            "            ",
            "   MMMMM    ",
            "  MMMMMMMM  ",
            " MMM E MMMM ",
            " MT   G TMM ",
            "   U F U  M ",
            "  k U G b   ",
            "  G         ",
            "   B   B    ",
            "            ",
        ],
        {
            "f": fence, "g": fence_gate, "M": mountain, "E": dungeon_entrance, "T": tent,
            "H": hay, "U": overworld_cauldron, "k": overworld_two_crates, "b": overworld_three_barrels, "B": banner,
        },
        walkable_chars={" ", "g", "E", "F"},
        description="A palisaded goblin camp built around a cave mouth.",
        item_map={"F": _spawn_campfire_kit},
        npc_map={"G": _spawn_goblin},
        destroyed_tile=ground,
    ),

    "shrine": build_blueprint(
        "shrine",
        "Shrine",
        [
            "     ",
            " #.# ",
            " .&. ",
            " #.# ",
            "     ",
        ],
        {"#": flower_field, ".": meadow, "&": altar},
        walkable_chars={"."},
        description="A simple stone shrine.",
    ),

    "empty_shop": build_blueprint(
        "empty_shop",
        "Empty Shop",
        [
            "         ",
            " #+#ww## ",
            " #.*.*b# ",
            " w*====w ",
            " #..*.c# ",
            " #w#+#w# ",
            "         ",
        ],
        {"#": wall, "w": window, "*": tavern_cobweb, ".": tavern_floor, "b": tavern_barrel, "c": tavern_crate, "S": tavern_floor, "+": door, "s": shelf, "t": shelf_two, "=": bar_counter},
        walkable_chars={".", "S", "+"},
        description="A traveling merchant's storefront.",
        npc_map={"S": _spawn_shopkeeper},
        destroyed_tile=tavern_floor,
    ),

    "shop": build_blueprint(
        "shop",
        "Shop",
        [
            "        ",
            " #+#w## ",
            " #.sts# ",
            " w..Sbw ",
            " w.===w ",
            " #...c# ",
            " ##+w## ",
            "        ",
        ],
        {"#": wall, "w": window, ".": tavern_floor, "b": tavern_barrel, "c": tavern_crate, "S": tavern_floor, "+": door, "s": shelf, "t": shelf_two, "=": bar_counter},
        walkable_chars={".", "S", "+"},
        description="A traveling merchant's storefront.",
        npc_map={"S": _spawn_shopkeeper},
    ),

    "tavern": build_blueprint(
        "tavern",
        "Tavern",
        [
            "            ",
            " Q##w##w### ",
            "  +.jsh...# ",
            " ##k.g..7.# ",
            " #p.....|Aw ",
            " wt..t..|.# ",
            " #p..pk.|c# ",
            " ##ww##+#w# ",
            "            ",
        ],
        {
            "#": wall, "w": window, ".": tavern_floor, "j": tavern_floor, "*": tavern_cobweb, "s": shelf, "h": shelf_two, "Q": quest_board, "o": tavern_floor, "r": tavern_floor, "g": tavern_floor, "c": tavern_crate, 
            "p": tavern_floor, "A": tavern_floor, "k": tavern_barrel_two, "I": bar_counter_two, "|": bar_counter_three, "7": bar_counter_four, "t": table, "+": door
        },
        walkable_chars={".", "p", "A", "o", "+"},
        description="A rowdy wayside tavern.",
        npc_map={"A": _spawn_innkeeper, "p": _spawn_tavern_patron, "g": _spawn_goblin, "o": _spawn_orc, "r": _spawn_goblin_archer},
        item_map={"c": _spawn_indoor_chest, "j": _spawn_book("history_of_mithrim")},
        destroyed_tile=tavern_floor,
    ),

    "empty_blacksmith": build_blueprint(
        # SQUARE + CHIMNEY: compact square with a stack poking out the roofline
        "empty_blacksmith",
        "Empty Blacksmith",
        [
            "        ",
            " ###### ",
            " wkF.s# ",
            " #.N..# ",
            " w....+ ",
            " #w##w# ",
            "        ",
        ],
        {
            "#": wall, "w": window, ".": floor, "B": floor, "F": forge, "N": anvil, "s": shelf_three, "+": door, "|": bar_counter_five, "k": tavern_barrel_two, "7": bar_counter_six,
            "t": table,
        },
        walkable_chars={".", "B", "+"},
        description="A soot-stained smithy, its chimney visible over the rooftops.",
        npc_map={"B": _spawn_blacksmith},
    ),

    "blacksmith": build_blueprint(
        # SQUARE + CHIMNEY: compact square with a stack poking out the roofline
        "blacksmith",
        "Blacksmith",
        [
            "          ",
            " #######  ",
            " w.|Fks#  ",
            " +.|.N.#  ",
            " #.7.B.#  ",
            " w.....#  ",
            " ##w#w##  ",
            "          ",
        ],
        {"#": wall, "w": window, ".": floor, "B": floor, "F": forge, "N": anvil, "s": shelf_three, "+": door, "|": bar_counter_five, "k": tavern_barrel_two, "7": bar_counter_six},
        walkable_chars={".", "B", "+"},
        description="A soot-stained smithy, its chimney visible over the rooftops.",
        npc_map={"B": _spawn_blacksmith},
    ),

    "empty_house": build_blueprint(
        # SMALL SQUARE: deliberately the plainest, smallest footprint -- reads as "just a house"
        "house",
        "House",
        [
            "        ",
            " ###w## ",
            " +.#bs# ",
            " #.#..w ",
            " w...t# ",
            " ##ww## ",
            "        ",
        ],
        {"#": wall, "w": window, ".": tavern_floor, "b": bed, "t": table, "V": tavern_floor, "+": door, "s": shelf,},
        walkable_chars={".", "V", "+"},
        description="A modest villager's home.",
        npc_map={"V": _spawn_villager},
    ),

    "house": build_blueprint(
        # SMALL SQUARE: deliberately the plainest, smallest footprint -- reads as "just a house"
        "house",
        "House",
        [
            "        ",
            " ##ww## ",
            " +..ss# ",
            " #...Vw ",
            " w.b.t# ",
            " ##ww## ",
            "        ",
        ],
        {"#": wall, "w": window, ".": tavern_floor, "b": bed, "t": table, "V": tavern_floor, "+": door, "s": shelf,},
        walkable_chars={".", "V", "+"},
        description="A modest villager's home.",
        npc_map={"V": _spawn_villager},
    ),

    "stable": build_blueprint(
        # LONG BARN: very elongated and short -- the most stretched-out silhouette on the map
        "stable",
        "Stable",
        [
            "         ",
            " ####### ",
            " #   *   ",
            " #*#+#+# ",
            " # #*# # ",
            " ####### ",
            "         ",
        ],
        {"#": fence, ".": floor, "h": hay, "+": fence_gate, "*": overworld_cobweb},
        walkable_chars={".", "+"},
        description="A drafty stable smelling of hay and horses.",
        npc_map={},
    ),


### Encounters

    "abandoned_campsite": build_blueprint(
        "abandoned_campsite",
        "Abandoned Campsite",
        [
            "    ",
            " i  ",
            "  t ",
            " cp ",
            "    ",
        ],
        {"t": tent, "c": ground, "p": ground, "i": giant_tree},
        walkable_chars={".", "p", "c",},
        description="An abandoned campsite.",
        item_map={"e": _spawn_indoor_chest, "p": _spawn_book("tattered_journal"), "c": _spawn_campfire_kit},
        destroyed_tile=ground,        
    ),

    "dragon_bones": build_blueprint(
        "dragon_bones",
        "Dragon Bones",
        [
            "i  i  ",
            " s   l",
            "  d   ",
            "l   t ",
            "  i   ",
        ],
        {"s": dragon_skull, "d": dragon_skeleton, "t": dragon_tail, "i": giant_tree, "l": tree},
        walkable_chars={".", "s", "d", "t"},
        description="The remains of a long-dead dragon.",
        item_map={"c": _spawn_indoor_chest, "b": _spawn_book("dragon_treatise")},
        destroyed_tile=ground,
    ),

    "owlbear_den": build_blueprint(
        "owlbear_den",
        "Owlbear Den",
        [
            "                ",
            "     ######     ",
            "   ####   ###   ",
            "  ##       ###  ",
            " ##    c    ### ",
            " ###        ### ",
            " ###       ###  ",
            "  ###    ###    ",
            "    ##  ##      ",
            "                ",
        ],
        {" ": ground, "#": mountain},
        walkable_chars={".", " "},
        description="A den used by an owlbear.",
        item_map={},
        npc_map={"c": _spawn_owlbear_cub},
        destroyed_tile=ground,
    ),

}


def register_structure_blueprint(blueprint):
    STRUCTURE_BLUEPRINTS[blueprint.key] = blueprint
    return blueprint


def get_structure_blueprint(structure_id):
    return STRUCTURE_BLUEPRINTS.get(structure_id)


def _remember_destroyed_tile(game_map, position, replacement):
    """Record what (x, y) should become if its tile is ever destroyed,
    so game.py's destroy_tile() can restore the structure's own floor
    (e.g. tavern_floor) instead of the bare overworld/dungeon default.
    Stored directly on game_map (lazily, via getattr/setattr) since Tile
    instances are shared singletons and can't carry this per-position."""
    replacements = getattr(game_map, "destructible_replacements", None)
    if replacements is None:
        replacements = {}
        game_map.destructible_replacements = replacements
    replacements[position] = replacement


def place_structure(game_map, structure_id, origin_x, origin_y, tile_overrides=None):
    blueprint = get_structure_blueprint(structure_id)
    if blueprint is None:
        return None

    width = len(blueprint.tile_map[0])
    height = len(blueprint.tile_map)

    if origin_x < 0 or origin_y < 0:
        return None

    if origin_x + width > game_map.width or origin_y + height > game_map.height:
        return None

    placed = []
    for dy, row in enumerate(blueprint.tile_map):
        for dx, char in enumerate(row):
            gx = origin_x + dx
            gy = origin_y + dy
            tile = tile_overrides.get((gx, gy)) if tile_overrides else None
            if tile is None:
                tile = blueprint.char_map.get(char, blueprint.default_tile)
            if tile is None:
                continue
            game_map.tiles[gy][gx] = tile
            placed.append((gx, gy, tile))
            if blueprint.destroyed_tile is not None and getattr(tile, "destructible", False):
                _remember_destroyed_tile(game_map, (gx, gy), blueprint.destroyed_tile)

    return placed


def _is_structure_base_tile(tile):
    """
    Whether it's safe to overwrite `tile` with part of a structure footprint.

    This used to be an allow-list of a few "plain ground" tiles
    (ground/grass/tall_grass/road). That was too narrow: overworld landmark
    anchors (e.g. Watchtower/Shrine in the mountains, Witch Hut in the
    swamp) are frequently handed tree, mountain, or lake tiles, none of
    which were in the allow-list. In terrain dominated by those tiles,
    place_structure_at_anchor's search window could never find a fully
    "clean" footprint, so it silently gave up and the structure was never
    placed on the map at all.

    Instead we block-list the handful of tiles that genuinely shouldn't be
    built over (water, dungeon entrances, other structures' walls) and
    allow everything else, since the structure's own tiles fully overwrite
    whatever terrain was there anyway.
    """
    from world.tile import dungeon_entrance
    from world.water_features import is_water_tile

    if tile is None:
        return False
    if tile is dungeon_entrance or tile is wall:
        return False
    if is_water_tile(tile):
        return False
    return True


def place_structure_at_anchor(game_map, structure_id, anchor_x, anchor_y, tile_overrides=None):
    blueprint = get_structure_blueprint(structure_id)
    if blueprint is None:
        return None

    width = len(blueprint.tile_map[0])
    height = len(blueprint.tile_map)

    if width >= game_map.width or height >= game_map.height:
        return None

    origin_x = max(0, min(anchor_x - max(1, width // 2), game_map.width - width))
    origin_y = max(0, min(anchor_y - max(1, height // 2), game_map.height - height))

    search_radius = max(3, min(game_map.width, game_map.height) // 2)

    # Expand outward from the anchor ring by ring (radius 0 = the anchor's
    # own origin) and return the first valid spot found. The old version
    # scanned offset_x/offset_y from -search_radius upward in a fixed
    # top-left-to-bottom-right order and returned the first success —
    # since search_radius spans up to half the map and the block-list
    # check now passes on almost any tile, that first candidate sat near
    # -search_radius, i.e. close to the map's corner rather than the
    # anchor, so towns kept drifting toward the top-left. Checking rings
    # in increasing radius order guarantees the closest valid position to
    # the anchor is the one that gets used.
    for radius in range(search_radius + 1):
        for offset_x in range(-radius, radius + 1):
            for offset_y in range(-radius, radius + 1):
                if max(abs(offset_x), abs(offset_y)) != radius:
                    continue  # already checked at a smaller radius

                candidate_x = origin_x + offset_x
                candidate_y = origin_y + offset_y
                if candidate_x < 0 or candidate_y < 0:
                    continue
                if candidate_x + width > game_map.width or candidate_y + height > game_map.height:
                    continue

                if not all(_is_structure_base_tile(game_map.tiles[candidate_y + dy][candidate_x + dx]) for dy in range(height) for dx in range(width)):
                    continue

                if tile_overrides:
                    candidate_tile_overrides = {
                        (gx, gy): tile for (gx, gy), tile in tile_overrides.items()
                        if candidate_x <= gx < candidate_x + width and candidate_y <= gy < candidate_y + height
                    }
                else:
                    candidate_tile_overrides = None

                placed = place_structure(game_map, structure_id, candidate_x, candidate_y, candidate_tile_overrides)
                if placed:
                    return placed

    return None


def _walkable_structure_positions(game_map, placed_tiles, occupied):
    positions = []
    for x, y, _ in placed_tiles:
        if (x, y) in occupied:
            continue
        if hasattr(game_map, "is_walkable"):
            walkable = game_map.is_walkable(x, y)
        else:
            walkable = not getattr(game_map.tiles[y][x], "blocked", True)
        if walkable:
            positions.append((x, y))
    return positions


def npcs_for_placement(structure_id, placed_tiles):
    """
    Instantiate the NPCs a structure's blueprint declares in its npc_map,
    given the placed_tiles returned by place_structure()/
    place_structure_at_anchor(). Public so any caller that places a
    structure directly — not just create_town_npcs()'s per-chunk town
    roll — can spawn its population too (e.g. the player's starting
    tavern, placed on its own in game.py).
    """
    blueprint = get_structure_blueprint(structure_id)
    return _spawns_from_entity_map(blueprint.npc_map, blueprint, placed_tiles) if blueprint else []


def monsters_for_placement(structure_id, placed_tiles):
    """
    Instantiate the Monsters a structure's blueprint declares in its
    monster_map, given the placed_tiles returned by place_structure()/
    place_structure_at_anchor() -- the monster equivalent of
    npcs_for_placement() above, for blueprints that want a squatter or
    guardian (giant rats nesting in a cabin, a skeleton warding a shrine,
    ...) baked directly into their ASCII art instead of spawned
    separately by whatever encounter/room system placed the building.
    """
    blueprint = get_structure_blueprint(structure_id)
    return _spawns_from_entity_map(blueprint.monster_map, blueprint, placed_tiles) if blueprint else []


def items_for_placement(structure_id, placed_tiles):
    """
    Instantiate the Items (currently: chests) a structure's blueprint
    declares in its item_map, given the placed_tiles returned by
    place_structure()/place_structure_at_anchor() -- the item equivalent
    of npcs_for_placement()/monsters_for_placement() above.

    Unlike NPCs and monsters, these don't belong in a turn-order entity
    list -- a caller should extend game_map.items_on_ground with the
    result instead (see create_town_npcs() below, and game.py's
    get_chest_at()/handle_item_pickup(), which already expect chests to
    live there).
    """
    blueprint = get_structure_blueprint(structure_id)
    return _spawns_from_entity_map(blueprint.item_map, blueprint, placed_tiles) if blueprint else []


def _spawns_from_entity_map(entity_map, blueprint, placed_tiles):
    """
    Shared by npcs_for_placement()/monsters_for_placement(): instantiate
    whatever `entity_map` (a blueprint's npc_map or monster_map) declares,
    at the exact positions marked in its ASCII art (e.g. the 'A' in the
    tavern layout, or a monster_map's 'r' in a cabin layout).

    place_structure() only returns the flat list of placed (x, y, tile)
    tuples, so to recover *which* placed tile corresponds to which char we
    re-walk blueprint.tile_map from the structure's origin (its top-left
    corner, i.e. the minimum x/y among placed_tiles) rather than changing
    place_structure's return shape, which other callers rely on.
    """
    if not entity_map or not placed_tiles:
        return []

    origin_x = min(x for x, _, _ in placed_tiles)
    origin_y = min(y for _, y, _ in placed_tiles)
    placed_positions = {(x, y) for x, y, _ in placed_tiles}

    spawns = []
    for dy, row in enumerate(blueprint.tile_map):
        for dx, char in enumerate(row):
            spawn_entity = entity_map.get(char)
            if spawn_entity is None:
                continue
            gx, gy = origin_x + dx, origin_y + dy
            if (gx, gy) not in placed_positions:
                continue
            spawned = spawn_entity(gx, gy)
            if spawned is not None:
                spawns.append(spawned)
    return spawns


def bounding_box_for_footprints(footprints, game_map, pad=4):
    """
    Compute a (min_x, min_y, max_x, max_y) box spanning every placed_tiles
    list in `footprints`, padded outward by `pad` tiles and clamped to
    the map -- used as TownNPC.wander_bounds so wandering stays roughly
    within the town/building's surroundings (roads, plaza) instead of
    drifting off toward the horizon. Returns None if `footprints` is
    empty (nothing to bound).
    """
    # Materialize first -- `footprints` may be a one-shot generator (see
    # create_town_npcs()'s call site), and walking it twice (once for xs,
    # once for ys) would silently leave the second pass empty otherwise.
    footprints = list(footprints)
    xs = [x for placed_tiles in footprints for x, _y, _tile in placed_tiles]
    ys = [y for placed_tiles in footprints for _x, y, _tile in placed_tiles]
    if not xs:
        return None
    return (
        max(0, min(xs) - pad),
        max(0, min(ys) - pad),
        min(game_map.width - 1, max(xs) + pad),
        min(game_map.height - 1, max(ys) + pad),
    )


def assign_npc_schedule_anchors(npcs, wander_bounds):
    """
    Post-processing step for freshly spawned TownNPCs: gives each one a
    shared `wander_bounds`, without changing any NPC factory's
    `(x, y) -> NPC` signature -- blueprint.npc_map entries and the
    Innkeeper/Shopkeeper/Townsfolk/... constructors are untouched; this
    only sets an attribute afterward, the same way place_structure()'s
    callers already treat "where things end up" as separate from "how
    they're built".

    `home` deliberately isn't touched here -- TownNPC.__init__() already
    defaults it to the NPC's own spawn tile (their designated spot from
    the blueprint's npc_map, e.g. a bed, a stall, a corner of a house),
    which is exactly where SLEEPING should send them. Doors are only
    ever a waypoint astar() naturally routes through on the way there
    (see TownNPC._pathfind_toward()), never the destination itself.
    """
    for npc in npcs:
        if isinstance(npc, TownNPC):
            npc.wander_bounds = wander_bounds


def create_town_npcs(game_map, town_buildings):
    """Create a small static population for overworld town buildings.

    If a building's blueprint declares an npc_map and/or a monster_map,
    its NPCs and monsters are spawned at the exact spots marked in the
    ASCII art. Otherwise this falls back to the older per-structure_id
    placement below, so blueprints that haven't been given an npc_map
    yet still get populated.

    Every spawned TownNPC also gets a wander_bounds shared across the
    whole town via assign_npc_schedule_anchors() -- see
    TownNPC.take_turn(). `home` needs no help here: it already defaults
    to each NPC's own spawn tile. assign_npc_schedule_anchors() is a
    no-op for anything that isn't a TownNPC, so mixing a blueprint's
    monster_map spawns (e.g. a squatter left behind after a raid) into
    the same list here is safe.
    """
    npcs = []
    occupied = set()

    wander_bounds = bounding_box_for_footprints(
        (placed_tiles for _structure_id, placed_tiles in town_buildings), game_map
    )

    for structure_id, placed_tiles in town_buildings:
        blueprint = get_structure_blueprint(structure_id)

        # Chests aren't turn-taking entities, so unlike npc_map/monster_map
        # below they go straight onto the map's item list rather than into
        # `npcs` -- and this runs unconditionally (not folded into the
        # npc_map/monster_map branch's `continue`) so a blueprint can have
        # an item_map with no population at all.
        if blueprint and blueprint.item_map:
            game_map.items_on_ground.extend(items_for_placement(structure_id, placed_tiles))

        if blueprint and (blueprint.npc_map or blueprint.monster_map):
            spawned = npcs_for_placement(structure_id, placed_tiles) + monsters_for_placement(structure_id, placed_tiles)
            assign_npc_schedule_anchors(spawned, wander_bounds)
            npcs.extend(spawned)
            occupied.update((entity.x, entity.y) for entity in spawned)
            continue

        positions = _walkable_structure_positions(game_map, placed_tiles, occupied)
        if not positions:
            continue

        structure_npcs = []
        if structure_id == "tavern":
            x, y = positions[len(positions) // 2]
            npc = Innkeeper(x, y)
            structure_npcs.append(npc)
            occupied.add((x, y))

            remaining = [pos for pos in positions if pos not in occupied]
            for x, y in random.sample(remaining, min(2, len(remaining))):
                npc = _spawn_tavern_patron(x, y)
                structure_npcs.append(npc)
                occupied.add((x, y))

        elif structure_id == "shop":
            x, y = positions[len(positions) // 2]
            npc = Shopkeeper(x, y)
            structure_npcs.append(npc)
            occupied.add((x, y))

        elif structure_id == "house":
            x, y = random.choice(positions)
            npc = Townsfolk(x, y)
            structure_npcs.append(npc)
            occupied.add((x, y))

        assign_npc_schedule_anchors(structure_npcs, wander_bounds)
        npcs.extend(structure_npcs)

    return npcs
