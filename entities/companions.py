import random

from entities.summons import SummonedEntity, _chebyshev_distance
from entities.monster import Monster, Disposition
from entities.town_npcs import TownNPC, NPCBehavior, DEFAULT_SCHEDULE, _behavior_for_hour
from core.pathfinding import (
    astar,
    FOLLOWER_PATHFINDING_MAX_EXPANSIONS,
    FOLLOWER_PATH_FAILURE_LIMIT,
    find_follow_path,
    is_following_entity_at,
    reset_follow_failures,
    update_follow_state,
)
from core.floating_text import FloatingText
from items.items import (
    iron_short_sword, leather_boots, padded_armor, short_bow,
    iron_dagger, oak_staff, steel_mace, studded_leather_armor,
    chainmail_armor, robes, round_shield, spell_book, holy_symbol,
    arrow, clone_item,
    Item, Chest, IndoorChest, OutdoorChest, LockedChest, Tools, Food,
    Weapon, Helmet, Boots, Armor, OffHand, Accessory, FocusItem, WEAPON_CATEGORIES, ARMOR_CATEGORIES,
)
from world.bloodstain import Bloodstain
from core.status_effects import (
    BlessingOfBloodlust, BlessingOfFortitude, CurseOfRot, ParryBuff, StatusEffect, DivineStrikeBuff, Poisoned, 
    AcidBurned, PowerAttackBuff, CunningActionDashBuff, EvasionBuff, Burning, Torchlight, ActionSurgeEffect, Hidden, 
    CurseOfWeakness, CurseOfBlindness, BlessingOfAgility, BlessingOfStrength, GuardBuff, PreciseStrikeBuff, Prepared, 
    FleetFooted, AppliedToxins, SpotTrapsEffect, DetectMagicEffect, HunterMarkBuff, Restrained, Frightened, is_restrained
)

# ---------------------------------------------------------------------------
# XP progression
# ---------------------------------------------------------------------------
# Same D&D 5e XP table player.py's XP_PROGRESSION uses, duplicated here
# rather than imported -- companions.py's own stat formulas (see
# CombatCompanion._recalculate_stats()'s docstring) are already kept
# independent of player.py on purpose, so a companion's leveling curve
# stays that way too.
COMPANION_XP_PROGRESSION = {
    1: 0,
    2: 300,
    3: 900,
    4: 2700,
    5: 6500,
    6: 14000,
    7: 23000,
    8: 34000,
    9: 48000,
    10: 64000,
    11: 85000,
    12: 100000,
    13: 120000,
    14: 140000,
    15: 165000,
    16: 195000,
    17: 225000,
    18: 265000,
    19: 305000,
    20: 355000,
}


# ---------------------------------------------------------------------------
# Ambient chatter
# ---------------------------------------------------------------------------
# Generic flavor lines a CombatCompanion occasionally chimes in with while
# following the player around -- see CombatCompanion.speak_ambient() below.
# Kept as a fallback pool for CompanionPersonality.ambient_lines: any
# personality that leaves its own list empty (or a companion built with
# personality=None resolving to nothing, which shouldn't happen but is
# handled defensively anyway) still has something to say rather than going
# silent.
COMPANION_AMBIENT_LINES = [
    "Quiet stretch, this. I don't trust it.",
    "You hear that? ...No? Must've been nothing.",
    "I've fought worse than this. Probably.",
    "Lead on. I'll watch your back.",
    "Remind me why we're doing this again?",
    "Something about this place gives me the chills.",
    "Could use a hot meal after this.",
    "Careful of your footing up ahead.",
    "I've got a good feeling about today.",
    "Just say the word and I'll cut them down.",
    "Doesn't hurt to keep your guard up here.",
    "Almost peaceful... for now.",
]

#: Player turns the whole party's ambient chatter is silenced after any
#: one companion speaks -- see Game._companion_ambient_cooldown (game.py)
#: and speak_ambient() below. Shared across every companion rather than
#: tracked per-companion, so recruiting a full party doesn't multiply how
#: often chatter interrupts play: only one line comes through per
#: interval, whichever companion's turn happens to roll it first.
COMPANION_AMBIENT_COOLDOWN_TURNS = 12

#: Rolled once per companion, per turn, only once the shared cooldown
#: above has cleared -- keeps chatter sounding occasional and organic
#: rather than firing like clockwork the instant the cooldown hits zero.
COMPANION_AMBIENT_CHANCE = 0.02

#: Turns a Cleric must wait between cast_heal() casts (see
#: CombatCompanion.heal_cooldown) -- stops a Cleric from spending every
#: single turn topping off chip damage instead of ever swinging a mace.
CLERIC_HEAL_COOLDOWN_TURNS = 16 # Same cooldown as HealingWord ability

# Turns between a Cleric companion's dedicated Revive ability uses.
CLERIC_REVIVE_COOLDOWN_TURNS = 60


# ---------------------------------------------------------------------------
# CompanionPersonality
# ---------------------------------------------------------------------------

class CompanionPersonality:
    """
    A companion's voice: the flavor-text pools speak_ambient()/level_up()/
    die() draw from, so two recruits standing in the same tavern don't
    read as the exact same person wearing different armor.

    Deliberately independent of CompanionClass/race (same reasoning as
    the old single COMPANION_AMBIENT_LINES pool this replaces) -- a
    personality is about *who this companion is*, not what they fight
    with, so any race/class combination can land any personality. Adding
    a new personality means adding one more instance to
    COMPANION_PERSONALITIES below; CombatCompanion itself never needs to
    change.

    `level_up_line`/`death_line` are optional single flavor lines (as
    opposed to `ambient_lines`, a pool sampled repeatedly) -- a
    companion only levels up or dies once per occurrence, so there's no
    need for variety within a single instance the way ambient chatter
    needs to avoid repeating itself turn after turn.

    `sad_ambient_lines`/`angry_ambient_lines` are extra pools
    speak_ambient() draws from instead of `ambient_lines` while the
    companion's CompanionMood (see above) is Sad/Angry, so the same
    stoic/jovial/grim/etc. voice still comes through even when what
    they're saying has turned bitter or dangerous. Both default to
    empty -- a personality that doesn't define its own falls back to
    `ambient_lines` via ambient_lines_for() below, so this is purely
    additive and no existing personality needs updating to keep working.
    """

    def __init__(
        self, personality_id, display_name, ambient_lines,
        level_up_line=None, death_line=None,
        sad_ambient_lines=None, angry_ambient_lines=None,
    ):
        self.id = personality_id
        self.display_name = display_name
        self.ambient_lines = list(ambient_lines)
        self.level_up_line = level_up_line
        self.death_line = death_line
        self.sad_ambient_lines = list(sad_ambient_lines or [])
        self.angry_ambient_lines = list(angry_ambient_lines or [])

    def ambient_lines_for(self, mood):
        """Which pool speak_ambient() should draw from for the given
        CompanionMood -- the mood-specific pool if this personality
        defines one, otherwise the everyday `ambient_lines` pool."""
        if mood == CompanionMood.SAD and self.sad_ambient_lines:
            return self.sad_ambient_lines
        if mood == CompanionMood.ANGRY and self.angry_ambient_lines:
            return self.angry_ambient_lines
        return self.ambient_lines

    def __repr__(self):
        return f"CompanionPersonality({self.id!r})"


#: Every recruitable personality. Purely flavor text -- none of it
#: affects stats, combat AI, or stance behavior, so new entries are
#: always additive and safe to tune without touching CombatCompanion.
COMPANION_PERSONALITIES = {
    "stoic": CompanionPersonality(
        "stoic", "Stoic",
        ambient_lines=[
            "I have nothing to report.",
            "We continue.",
            "No complaints here.",
            "Stay alert. That's all I'll say.",
            "I've seen worse roads than this one.",
        ],
        level_up_line="Stronger. Good.",
        death_line="No words. Just silence, then stillness.",
        sad_ambient_lines=[
            "...",
            "We march. That's all there is to do now.",
            "I'll grieve later. Not now.",
            "One less at my side. Noted.",
        ],
        angry_ambient_lines=[
            "Careful. I'm not in the mood.",
            "Don't push me right now.",
            "I'm holding this together by a thread.",
        ],
    ),
    "jovial": CompanionPersonality(
        "jovial", "Jovial",
        ambient_lines=[
            "Ha! Remember that last fight? Good times.",
            "You know, I actually like it out here.",
            "Bet you five gold we find treasure today.",
            "This is the life, eh? Well -- mostly.",
            "Sing with me! ...No? Fine, I'll manage alone.",
            "I could do this every day and never tire of it.",
        ],
        level_up_line="Ha! Getting stronger by the day! Drinks are on me later.",
        death_line="Heh... not bad, for a life... not bad at all...",
        sad_ambient_lines=[
            "...Haven't got a joke for this one.",
            "Wish I could laugh this off. Can't, this time.",
            "We'll drink to them later. Properly.",
            "Feels quieter out here without them.",
        ],
        angry_ambient_lines=[
            "Not laughing. Not today.",
            "Say something funny. I dare you.",
            "I've got half a mind to hit something. Anything.",
        ],
    ),
    "grim": CompanionPersonality(
        "grim", "Grim",
        ambient_lines=[
            "Everything out here wants us dead. Remember that.",
            "Don't get comfortable. Comfortable people die first.",
            "I've buried better folk than us on roads like this.",
            "The quiet never lasts. It never does.",
            "Watch the treeline. Always watch the treeline.",
        ],
        level_up_line="Another step from the grave. For now.",
        death_line="...I knew it would end like this.",
        sad_ambient_lines=[
            "Told you. Didn't I tell you.",
            "One more name for the list.",
            "This is what this road does. Always has.",
            "Don't get attached. See what happens.",
        ],
        angry_ambient_lines=[
            "Something's going to pay for this.",
            "I want blood. Simple as that.",
            "Keep talking. See where it gets you.",
        ],
    ),
    "sarcastic": CompanionPersonality(
        "sarcastic", "Sarcastic",
        ambient_lines=[
            "Oh good, more walking. My favorite.",
            "Truly, a thrilling adventure so far.",
            "Do tell me again why this was a good idea.",
            "I'm thrilled. Can you tell? I'm being thrilled right now.",
            "Sure, let's just wander toward the scary noise. Great plan.",
            "Riveting scenery. Just riveting.",
        ],
        level_up_line="Oh look, I'm marginally less likely to die now. Thrilling.",
        death_line="Figures. Should've... seen this... coming...",
        sad_ambient_lines=[
            "Great. Fantastic. Love that for us.",
            "No witty remark. Not one. Take that in.",
            "Sure, let's just keep going like nothing happened.",
            "I'm fine. Totally fine. Definitely.",
        ],
        angry_ambient_lines=[
            "I'm real close to saying something I'll regret.",
            "Oh, I have PLENTY to say right now.",
            "Test me. Go on. See what happens.",
        ],
    ),
    "devout": CompanionPersonality(
        "devout", "Devout",
        ambient_lines=[
            "The light watches over us on this road.",
            "I say a quiet prayer before every journey.",
            "Whatever waits ahead, faith will see us through.",
            "This place feels forsaken. We should be careful.",
            "Even in darkness, there is always a light to find.",
        ],
        level_up_line="I feel the light's favor growing within me.",
        death_line="Into the light... I go gladly...",
        sad_ambient_lines=[
            "Rest now, in the light. I'll carry the rest of this.",
            "Even the faithful grieve. I won't pretend otherwise.",
            "I'll light a candle when we make camp.",
            "The light feels distant today.",
        ],
        angry_ambient_lines=[
            "Forgive me -- I am struggling to find peace right now.",
            "I pray for patience. It is not coming easily.",
            "Do not test me. Even faith has its limits.",
        ],
    ),
    "greedy": CompanionPersonality(
        "greedy", "Greedy",
        ambient_lines=[
            "You smell that? Gold. I'm sure of it.",
            "Split evenly, right? RIGHT?",
            "I didn't sign up for danger. I signed up for coin.",
            "That looked expensive. We should have grabbed it.",
            "Every corpse is a coin purse waiting to be found.",
        ],
        level_up_line="Stronger AND more valuable. Excellent.",
        death_line="My share... someone... take my share...",
        sad_ambient_lines=[
            "Didn't even get to split their share fair.",
            "No amount of gold fixes this one.",
            "...I'll take a smaller cut this time. Out of respect.",
            "That's one less to split with, at least. ...Too soon?",
        ],
        angry_ambient_lines=[
            "Somebody's going to owe me for this.",
            "I want payment. In blood, if coin won't do.",
            "Watch your step. I'm not feeling generous.",
        ],
    ),
}


def random_personality():
    """Pick a random CompanionPersonality for a freshly recruited
    companion that wasn't given one explicitly (see CombatCompanion.
    __init__'s `personality` parameter)."""
    return random.choice(list(COMPANION_PERSONALITIES.values()))


# ---------------------------------------------------------------------------
# CompanionStance
# ---------------------------------------------------------------------------

class CompanionStance:
    """
    Player-selectable combat orders for a CombatCompanion (set via
    game.py's COMPANION_MENU). Plain string constants, same style as
    story_framework.py's StoryEvent/FailureMode -- no behavior lives on
    these; they're just the vocabulary CombatCompanion._select_target()
    and take_turn() switch on.
    """
    WEAKEST = "weakest"     # lowest current HP among valid targets
    NEAREST = "nearest"     # closest to the companion (default)
    FARTHEST = "farthest"   # farthest valid target still in range/LOS
    PROTECT = "protect"     # closest to the owner, not to the companion
    PASSIVE = "passive"     # never initiates attacks


# ---------------------------------------------------------------------------
# CompanionMood
# ---------------------------------------------------------------------------
# Party morale, separate from CompanionStance (which is player-selected
# combat orders). Mood moves on its own in response to events -- right
# now just a party member dying (see CombatCompanion.die()) -- and only
# ever escalates or recovers one tier at a time via set_mood()/decay, so
# it can't be skipped past. MOOD_ORDER's index is that tier ranking;
# MOOD_ATTACK_PENALTY/MOOD_MUTINY_CHANCE (further down, once combat
# effects land) key off these same values.

class CompanionMood:
    NEUTRAL = "neutral"   # default -- no combat penalty
    SAD = "sad"           # grieving/shaken -- combat penalty
    ANGRY = "angry"       # combat penalty, may turn on the owner


#: Low -> high severity, so set_mood()/recover_mood() can step between
#: tiers by index instead of hardcoding each transition pair.
MOOD_ORDER = [CompanionMood.NEUTRAL, CompanionMood.SAD, CompanionMood.ANGRY]

#: Flat penalty to attack rolls (not damage) while in each mood -- see
#: CombatCompanion.effective_attack_bonus. NEUTRAL has no entry, so
#: .get(mood, 0) below falls back to no penalty.
MOOD_ATTACK_PENALTY = {
    CompanionMood.SAD: -1,
    CompanionMood.ANGRY: -3,
}

#: Per-turn chance an Angry companion turns on its owner instead of
#: taking a normal turn -- see CombatCompanion._attempt_mutiny().
MOOD_MUTINY_CHANCE = 0.08

#: Penalties for wielding/wearing gear outside a companion's proficiencies --
#: same values player.py applies (weapon: to attack roll and damage; armor
#: pieces: to AC, per piece).
NONPROFICIENT_WEAPON_PENALTY = -8
NONPROFICIENT_ARMOR_PENALTY = -4

#: Turns of passive decay before a non-Neutral mood steps back one tier
#: -- see CombatCompanion.take_turn()'s mood_recovery_timer handling.
MOOD_RECOVERY_TURNS = 30


# ---------------------------------------------------------------------------
# CompanionClass
# ---------------------------------------------------------------------------

class CompanionClass:
    """
    Static description of one companion "class" -- the equivalent of a
    Player subclass (Fighter, Rogue, ...) in player.py, but plain data
    instead of a class hierarchy, since a companion never needs the
    inventory/leveling-UI machinery a playable class carries. Adding a
    new class means adding one more instance below; CombatCompanion
    itself never needs to change.
    """

    def __init__(
        self,
        name,
        hit_die,
        ability_scores,
        primary_stat,
        combat_style,
        weapon,
        armor=None,
        off_hand=None,
        boots=None,
        focus=None,
        saving_throw_proficiencies=None,
        weapon_proficiencies=None,
        armor_proficiencies=None,
        damage_type="slashing",
        attack_range=1,
        ammo_item_name=None,
        abilities=None,
    ):
        self.name = name
        self.hit_die = hit_die
        #: {"strength": 15, "dexterity": 13, ...} -- same shape every
        #: Player subclass hardcodes in its own __init__.
        self.ability_scores = dict(ability_scores)
        self.primary_stat = primary_stat

        #: "melee" or "ranged" -- decides which half of the (upcoming)
        #: combat AI a companion of this class runs.
        self.combat_style = combat_style

        #: Real Weapon/Armor/Boots/FocusItem instances from items.items,
        #: so AC and attack bonuses come from the same equipment data the
        #: player uses -- no parallel item system for companions.
        self.weapon = weapon
        self.armor = armor
        self.off_hand = off_hand
        self.boots = boots
        #: A FocusItem (spell_book, holy_symbol, ...) for Wizard/Cleric-
        #: style classes -- see CombatCompanion._recalculate_stats() for
        #: how its spell_bonus factors in. Companions don't have a
        #: separate spellcasting system yet, so this is a stand-in:
        #: a "caster" companion still just swings its weapon (a staff,
        #: a mace), with the focus nudging its effectiveness rather than
        #: unlocking real spells.
        self.focus = focus

        self.saving_throw_proficiencies = {
            "STR": False, "DEX": False, "CON": False,
            "INT": False, "WIS": False, "CHA": False,
        }

        self.weapon_proficiencies = list(weapon_proficiencies or [])
        self.armor_proficiencies = list(armor_proficiencies or [])

        #: Damage type logged/passed to take_damage() on a hit -- items.py's
        #: Weapon doesn't carry one, so it lives on the class instead
        #: (e.g. a sword class is "slashing", a bow class is "piercing").
        self.damage_type = damage_type

        #: 1 for melee (adjacency); a real tile radius for ranged
        #: classes, to also be checked against game.check_line_of_sight().
        self.attack_range = attack_range
        #: None for melee/unlimited casters; the item name (e.g. "Arrow")
        #: a ranged class draws from the *player's* shared inventory
        #: instead of carrying its own private ammo pool -- see
        #: CombatCompanion._ammo_count()/_consume_ammo().
        self.ammo_item_name = ammo_item_name

        self.abilities = {}

    def __repr__(self):
        return f"CompanionClass({self.name!r}, style={self.combat_style!r})"


#: A companion Fighter: heavy melee, high HP/AC, unlimited attacks -- the
#: sword-and-board frontliner. Equipment mirrors player.py's own Fighter
#: as closely as a companion's (currently helmet-less, off-hand-less)
#: equipment slots allow.
FIGHTER = CompanionClass(
    name="Fighter",
    hit_die=10,
    ability_scores={
        "strength": 15, "dexterity": 13, "constitution": 14,
        "intelligence": 8, "wisdom": 12, "charisma": 10,
    },
    primary_stat="strength",
    combat_style="melee",
    weapon=iron_short_sword,
    armor=padded_armor,
    boots=leather_boots,
    saving_throw_proficiencies = {
        "STR": True, "CON": True,
        "DEX": False, "INT": False, 
        "WIS": False, "CHA": False,
    },    
    weapon_proficiencies=["Battleaxe", "Handaxe", "Light Hammer", "Warhammer", "Hammer", "Shortsword", "Longsword", "Dagger", "Mace", "Flail", "Rapier", "Polearm"],
    armor_proficiencies=["Light", "Medium", "Heavy", "Shield"],
    damage_type="slashing",
    attack_range=1,
    
    abilities = {}
)

#: A companion Ranger: ranged skirmisher, armed with a real Short Bow
#: (items.py) now that bows/arrows exist. attack_range is a tile radius
#: for the AI's range+line-of-sight check below -- a separate,
#: game-balance concern from the bow's own damage_dice/attack_bonus.
RANGER = CompanionClass(
    name="Ranger",
    hit_die=8,
    ability_scores={
        "strength": 10, "dexterity": 16, "constitution": 12,
        "intelligence": 10, "wisdom": 14, "charisma": 8,
    },
    primary_stat="dexterity",
    combat_style="ranged",
    weapon=short_bow,
    armor=padded_armor,
    boots=leather_boots,
    saving_throw_proficiencies = {
        "STR": True, "DEX": True,
        "CON": False, "INT": False, 
        "WIS": False, "CHA": False,
    },    
    weapon_proficiencies=["Longbow", "Shortbow", "Shortsword", "Longsword", "Dagger"],
    armor_proficiencies=["Light", "Medium"],
    damage_type="piercing",
    attack_range=6,
    ammo_item_name="Arrow",
    abilities = {}
)

#: A companion Rogue: a fast, finesse-fighting duelist -- adjacent
#: combat (no ranged AI/ammo needed for a thrown or melee dagger) but
#: with Dexterity, not Strength, as the primary stat, and a lighter
#: hit die/armor than Fighter to match.
ROGUE = CompanionClass(
    name="Rogue",
    hit_die=8,
    ability_scores={
        "strength": 10, "dexterity": 16, "constitution": 12,
        "intelligence": 12, "wisdom": 10, "charisma": 12,
    },
    primary_stat="dexterity",
    combat_style="melee",
    weapon=iron_dagger,
    armor=studded_leather_armor,
    boots=leather_boots,
    saving_throw_proficiencies = {
        "DEX": True, "INT": True,
        "STR": False, "CON": False, 
        "WIS": False, "CHA": False,
    },    
    weapon_proficiencies=["Dagger", "Shortsword", "Rapier", "Hand Crossbow"],
    armor_proficiencies=["Light"],
    damage_type="piercing",
    attack_range=1,    
    abilities = {}
)

#: A companion Wizard: squishy and Intelligence-driven, wielding a
#: quarterstaff (already carries its own spell_bonus/attack_bonus in
#: items.py) plus a spell_book focus for a further boost. Companions
#: don't have real spellcasting yet -- see CompanionClass.focus's
#: docstring -- so this is "a battle-mage swinging a staff, backed by
#: a grimoire" rather than an actual spellcaster, until that system
#: exists.
WIZARD = CompanionClass(
    name="Wizard",
    hit_die=6,
    ability_scores={
        "strength": 8, "dexterity": 12, "constitution": 12,
        "intelligence": 16, "wisdom": 10, "charisma": 10,
    },
    primary_stat="intelligence",
    combat_style="ranged",
    weapon=oak_staff,
    armor=robes,
    boots=leather_boots,
    focus=spell_book,
    saving_throw_proficiencies = {
        "INT": True, "WIS": True,
        "STR": False, "DEX": False, 
        "CON": False, "CHA": False,
    },
    weapon_proficiencies=["Quarterstaff", "Dagger", "Orb"],
    armor_proficiencies=["Light"],
    damage_type="magic",
    attack_range=5,    
    abilities = {}
)

#: A companion Cleric: a Wisdom-driven frontline healer/support
#: archetype -- mace and shield, medium armor, a holy_symbol focus.
#: The round_shield's ac_bonus (and any future off-hand attack_bonus
#: penalty on a heavier shield) is what motivated
#: CombatCompanion._recalculate_stats() picking up off_hand's own
#: attack_bonus, not just its ac_bonus.
CLERIC = CompanionClass(
    name="Cleric",
    hit_die=8,
    ability_scores={
        "strength": 13, "dexterity": 10, "constitution": 13,
        "intelligence": 10, "wisdom": 16, "charisma": 10,
    },
    primary_stat="wisdom",
    combat_style="melee",
    weapon=steel_mace,
    armor=chainmail_armor,
    off_hand=round_shield,
    boots=leather_boots,
    focus=holy_symbol,
    saving_throw_proficiencies = {
        "WIS": True, "CHA": True,
        "STR": False, "DEX": False, 
        "CON": False, "INT": False,
    },
    weapon_proficiencies=["Mace", "Hammer", "Warhammer", "Quarterstaff", "Flail", "Dagger"],
    armor_proficiencies=["Light", "Medium", "Shield"],
    damage_type="bludgeoning",
    attack_range=1,    
    abilities = {}
)


#: CompanionClass.ammo_item_name -> the real items.py Item template it
#: refers to, so a newly-recruited companion can be handed a starting
#: stack of it (see CombatCompanion.grant_starting_ammo()) without this
#: module hardcoding "arrow" outside the one place ammo types are
#: declared. Add an entry here whenever a future CompanionClass names a
#: new ammo_item_name.
AMMO_ITEM_TEMPLATES = {
    "Arrow": arrow,
}


# ---------------------------------------------------------------------------
# RACE_CLASS_VISUALS
# ---------------------------------------------------------------------------

#: (race name, class name) -> (char, color) -- the shared "what does an
#: adventurer of this race+class look like" table. Lives here rather than
#: in game.py (its original home) because it's used by two independent
#: things that shouldn't have to import all of game.py to get at it:
#:   - game.py's own character creation, which sets self.race_class_visuals
#:     = RACE_CLASS_VISUALS and looks it up exactly as before.
#:   - world/structures.py's tavern patrons (see _spawn_tavern_patron()),
#:     which give a would-be CombatCompanion recruit the same race/class
#:     sprite the player themselves could have chosen, rather than a
#:     generic Townsfolk look -- tavern patrons ARE the recruitable pool.
#: race/class name strings match races.py's Race.name and each Player
#: subclass's __name__ (e.g. "Drow Elf" / "Fighter") -- not every
#: CompanionClass above has a matching entry yet (only Fighter/Rogue/
#: Wizard/Cleric are covered; Ranger's own visual entry is a follow-up),
#: since this table predates the CompanionClass catalogue and was only
#: ever driven by which Player subclasses exist.
RACE_CLASS_VISUALS = {
    # ── Human ─────────────────────────────────────────────────────
    ("Human",           "Fighter"): ("HF",  (255, 255, 255)),
    ("Human",           "Rogue"):   ("HR",  (255, 255,   0)),
    ("Human",           "Wizard"):  ("HW",  (  0, 200, 255)),
    ("Human",           "Cleric"):  ("HC",  (255, 215,   0)),
    ("Human",           "Ranger"):  ("HG",  (  0, 215,   0)),

    # ── Elf lineages ───────────────────────────────────────────────
    ("Drow Elf",        "Fighter"): ("EF",  (100,   0, 130)),
    ("Drow Elf",        "Rogue"):   ("ER",  (150,   0, 180)),
    ("Drow Elf",        "Wizard"):  ("EW",  (200,   0, 220)),
    ("Drow Elf",        "Cleric"):  ("EC",  (255, 255,   0)),
    ("Drow Elf",        "Ranger"):  ("EG",  (  5, 255,   0)),

    ("High Elf",        "Fighter"): ("HEF", (180, 220, 180)),
    ("High Elf",        "Rogue"):   ("HER", (130, 190, 130)),
    ("High Elf",        "Wizard"):  ("HEW", ( 80, 150, 255)),
    ("High Elf",        "Cleric"):  ("HEC", (255, 255, 180)),
    ("High Elf",        "Ranger"):  ("HEG", (  5, 255, 180)),

    ("Wood Elf",        "Fighter"): ("WEF", ( 80, 140,  60)),
    ("Wood Elf",        "Rogue"):   ("WER", ( 60, 120,  40)),
    ("Wood Elf",        "Wizard"):  ("WEW", ( 40, 160,  80)),
    ("Wood Elf",        "Cleric"):  ("WEC", (200, 220, 120)),
    ("Wood Elf",        "Ranger"):  ("WEG", (  0, 220, 120)),

    # ── Dwarf lineages ─────────────────────────────────────────────
    ("Hill Dwarf",      "Fighter"): ("DF",  (180, 120,  60)),
    ("Hill Dwarf",      "Rogue"):   ("DR",  (200, 150,   0)),
    ("Hill Dwarf",      "Wizard"):  ("DW",  (100, 150, 255)),
    ("Hill Dwarf",      "Cleric"):  ("DC",  (255, 215,   0)),
    ("Hill Dwarf",      "Ranger"):  ("DG",  (  0, 215,   0)),

    ("Mountain Dwarf",  "Fighter"): ("MDF", (160, 100,  50)),
    ("Mountain Dwarf",  "Rogue"):   ("MDR", (130,  80,  40)),
    ("Mountain Dwarf",  "Wizard"):  ("MDW", ( 90, 110, 200)),
    ("Mountain Dwarf",  "Cleric"):  ("MDC", (220, 190,  80)),
    ("Mountain Dwarf",  "Ranger"):  ("MDG", (  0, 190,  80)),

    ("Duergar",         "Fighter"): ("DGF", (100,  90,  90)),
    ("Duergar",         "Rogue"):   ("DGR", ( 80,  70,  70)),
    ("Duergar",         "Wizard"):  ("DGW", ( 70,  80, 130)),
    ("Duergar",         "Cleric"):  ("DGC", (180, 170, 140)),
    ("Duergar",         "Ranger"):  ("DGG", (  0, 170, 140)),

    # ── Tiefling lineages ──────────────────────────────────────────
    # Zariel — ember orange (martial fury)
    ("Zariel",       "Fighter"): ("ZTF", (210,  80,  20)),
    ("Zariel",       "Rogue"):   ("ZTR", (190,  60,  10)),
    ("Zariel",       "Wizard"):  ("ZTW", (240, 110,  40)),
    ("Zariel",       "Cleric"):  ("ZTC", (255, 180,  60)),
    ("Zariel",       "Ranger"):  ("ZTG", (255, 180,  60)),
    # Levistus — ice blue (cold cunning)
    ("Levistus",     "Fighter"): ("LTF", ( 60, 120, 200)),
    ("Levistus",     "Rogue"):   ("LTR", ( 40, 100, 180)),
    ("Levistus",     "Wizard"):  ("LTW", ( 80, 160, 240)),
    ("Levistus",     "Cleric"):  ("LTC", (160, 210, 255)),
    ("Levistus",     "Ranger"):  ("LTG", (160, 210, 255)),
    # Dispater — iron violet (infiltrator)
    ("Dispater",     "Fighter"): ("DTF", (110,  70, 140)),
    ("Dispater",     "Rogue"):   ("DTR", ( 90,  50, 120)),
    ("Dispater",     "Wizard"):  ("DTW", (140,  90, 180)),
    ("Dispater",     "Cleric"):  ("DTC", (200, 160, 255)),
    ("Dispater",     "Ranger"):  ("DTG", (200, 160, 255)),
    # Mephistopheles — arcane teal (arcanist)
    ("Mephistopheles", "Fighter"): ("MTF", ( 20, 160, 140)),
    ("Mephistopheles", "Rogue"):   ("MTR", ( 10, 130, 110)),
    ("Mephistopheles", "Wizard"):  ("MTW", ( 40, 200, 180)),
    ("Mephistopheles", "Cleric"):  ("MTC", (160, 240, 220)),
    ("Mephistopheles", "Ranger"):  ("MTG", (160, 240, 220)),

    # ── Dragonborn lineages ────────────────────────────────────────
    ("Red Dragonborn",   "Fighter"): ("RDF", (180,  40,  20)),
    ("Red Dragonborn",   "Rogue"):   ("DBR", (160,  30,  10)),
    ("Red Dragonborn",   "Wizard"):  ("RDW", (220,  60,  30)),
    ("Red Dragonborn",   "Cleric"):  ("RDC", (255, 200,  60)),
    ("Red Dragonborn",   "Ranger"):  ("RDG", (255, 200,  60)),

    ("Blue Dragonborn",  "Fighter"): ("BDF", ( 40,  80, 200)),
    ("Blue Dragonborn",  "Rogue"):   ("BDR", ( 30,  60, 170)),
    ("Blue Dragonborn",  "Wizard"):  ("BDW", ( 60, 120, 255)),
    ("Blue Dragonborn",  "Cleric"):  ("BDC", (200, 220, 255)),
    ("Blue Dragonborn",  "Ranger"):  ("BDG", (200, 220, 255)),

    ("Gold Dragonborn",  "Fighter"): ("GDF", (200, 160,  20)),
    ("Gold Dragonborn",  "Rogue"):   ("GDR", (180, 140,  10)),
    ("Gold Dragonborn",  "Wizard"):  ("GDW", (240, 200,  60)),
    ("Gold Dragonborn",  "Cleric"):  ("GDC", (255, 230, 120)),
    ("Gold Dragonborn",  "Ranger"):  ("GDG", (255, 230, 120)),

    ("Green Dragonborn", "Fighter"): ("GNF", ( 30, 130,  50)),
    ("Green Dragonborn", "Rogue"):   ("GNR", ( 20, 110,  40)),
    ("Green Dragonborn", "Wizard"):  ("GNW", ( 40, 160,  70)),
    ("Green Dragonborn", "Cleric"):  ("GNC", (160, 220, 100)),
    ("Green Dragonborn", "Ranger"):  ("GNG", (160, 220, 100)),
}

# Ranger doesn't have its own visuals yet -- reuse each race's Rogue
# sprite as a placeholder so a Ranger CombatCompanion/tavern patron
# still renders something sensible instead of falling back to the
# generic '@' white default. Swap in real Ranger entries above once
# they're designed; every consumer just does
# RACE_CLASS_VISUALS.get((race, class_name)), so nothing else needs to
# change when that happens -- this block can simply be deleted.
# RACE_CLASS_VISUALS.update({
#     (race, "Ranger"): visual
#     for (race, class_name), visual in list(RACE_CLASS_VISUALS.items())
#     if class_name == "Rogue"
# })


# ---------------------------------------------------------------------------
# DAMAGE_TYPE_FLAVOR
# ---------------------------------------------------------------------------

#: Per-damage_type ambient flavor for a CombatCompanion's attack
#: messages (see CombatCompanion._resolve_attack()) -- keyed by
#: CompanionClass.damage_type, so a Wizard's "magic" attacks read
#: distinctly from a Ranger's "piercing" ones, a Fighter's "slashing",
#: or a Cleric's "bludgeoning", turn after turn, not just once.
#:
#: Each entry has four pools _resolve_attack() draws from at random:
#:   "melee_verbs"/"ranged_verbs" -- short action phrase for the
#:       attack-roll announcement line, e.g. "{name} swings: [...] vs
#:       AC ...!" (no target mentioned yet, matching that line's
#:       existing format). Split by delivery, not just damage type, so
#:       Rogue's melee piercing dagger ("stabs") doesn't borrow Ranger's
#:       ranged piercing arrow language ("looses a shot") or vice versa.
#:   "hits"/"misses" -- full sentence templates for the follow-up
#:       result line, filled in via str.format(name=..., target=...,
#:       damage=...). These describe the moment of impact, which reads
#:       fine regardless of how the attack was delivered, so they're
#:       not split by melee/ranged the way the verbs are.
#:
#: A damage_type without its own entry (a future CompanionClass this
#: table hasn't caught up with yet) falls back to _DEFAULT_DAMAGE_FLAVOR
#: rather than raising a KeyError mid-combat.
DAMAGE_TYPE_FLAVOR = {
    "slashing": {
        "melee_verbs": ["swings", "slashes", "cuts", "hacks"],
        "ranged_verbs": ["hurls a blade", "flings a throwing knife"],
        "hits": [
            "{name}'s blade bites into {target} for {damage} damage!",
            "{name} carves a deep gash into {target} for {damage} damage!",
            "{name}'s strike opens a wound on {target} for {damage} damage!",
        ],
        "misses": [
            "{name}'s blade whistles past {target}!",
            "{target} twists aside, and {name}'s strike cuts only air!",
        ],
    },
    "piercing": {
        "melee_verbs": ["stabs", "lunges", "jabs", "thrusts"],
        "ranged_verbs": ["looses a shot", "fires an arrow", "lets an arrow fly", "looses a bolt"],
        "hits": [
            "{name}'s point punches through {target} for {damage} damage!",
            "{name} skewers {target} for {damage} damage!",
            "{name}'s strike drives deep into {target} for {damage} damage!",
        ],
        "misses": [
            "{name}'s thrust glances off {target}'s guard!",
            "{target} sidesteps, and {name}'s shot finds nothing!",
        ],
    },
    "bludgeoning": {
        "melee_verbs": ["swings a crushing blow", "hammers", "smashes", "brings a mace down"],
        "ranged_verbs": ["hurls a stone", "flings a sling shot"],
        "hits": [
            "{name} crushes {target} for {damage} damage!",
            "{name}'s blow slams into {target} for {damage} damage!",
            "{name} batters {target} for {damage} damage!",
        ],
        "misses": [
            "{name}'s blow crashes into empty ground!",
            "{target} ducks under {name}'s swing!",
        ],
    },
    "magic": {
        "melee_verbs": ["channels a burst of force into a strike", "lashes out with a spell-charged blow"],
        "ranged_verbs": [
            "channels a bolt of arcane energy", "weaves a crackling spell",
            "hurls a surge of magic", "unleashes a burst of arcane force",
        ],
        "hits": [
            "{name}'s spell scorches {target} for {damage} damage!",
            "Arcane energy detonates against {target} for {damage} damage!",
            "{name}'s magic tears into {target} for {damage} damage!",
        ],
        "misses": [
            "{name}'s spell fizzles against {target}'s guard!",
            "A bolt of raw magic streaks past {target} and dissipates!",
        ],
    },
}

#: Fallback flavor for any damage_type not covered above, so an
#: unrecognized type degrades to the plain original wording instead of
#: a KeyError.
_DEFAULT_DAMAGE_FLAVOR = {
    "melee_verbs": ["attacks"],
    "ranged_verbs": ["attacks from range"],
    "hits": ["{name} hits {target} for {damage} damage!"],
    "misses": ["{name} misses {target}!"],
}


# ---------------------------------------------------------------------------
# CombatCompanion
# ---------------------------------------------------------------------------

class CombatCompanion(SummonedEntity):
    """
    A recruited ally that actually fights -- built from a race
    (races.py) and a CompanionClass (above), the same two ingredients a
    player character is built from.

    Construction happens in two steps, mirroring character creation in
    game.py (start_game() sets up a fresh Player, *then* calls
    self.player.race.apply_traits(self.player, self) -- see game.py's
    apply_traits() call site):

        companion = CombatCompanion(x, y, name, color, owner, race, RANGER)
        companion.apply_race(game_instance)   # racial bonuses + logging

    Splitting it this way -- rather than requiring a Game instance up
    front in __init__ -- keeps a companion constructible before one
    exists (tests, tooling) and matches the existing player-creation
    call order exactly.
    """

    #: Same reasoning as EscortCompanion.FOLLOW_DISTANCE -- how close a
    #: companion tries to stay to its owner before pathfinding closer.
    FOLLOW_DISTANCE = 1
    follows_player = True

    #: How far (in tiles) a companion will voluntarily leave its owner
    #: to chase down a target -- mirrors Imp/Celestial's hardcoded 8.
    DETECTION_RADIUS = 6

    #: Chebyshev distance from the owner beyond which the companion drops
    #: whatever it's doing (fighting, healing, chasing) and heads straight
    #: back -- a chase can drift a companion well past DETECTION_RADIUS
    #: turn after turn even though each individual step looked reasonable.
    LEASH_DISTANCE = 8

    #: How far (in tiles) a companion will go to fetch its own spent
    #: ammo, and how many turns it waits before trying again after a
    #: failed attempt (unreachable arrow, full inventory).
    AMMO_PICKUP_RADIUS = 6
    AMMO_PICKUP_RETRY_TURNS = 10
    _ammo_pickup_cooldown = 0

    #: Turns to idle between wander steps once dismissed -- reuses
    #: TownNPC's own pacing (see _take_dismissed_turn()) rather than
    #: picking a separate value.
    WANDER_INTERVAL = TownNPC.WANDER_INTERVAL

    _ability_name_map = {
        "STR": "strength",
        "DEX": "dexterity",
        "CON": "constitution",
        "INT": "intelligence",
        "WIS": "wisdom",
        "CHA": "charisma",
    }

    def __init__(self, x, y, name, color, owner, race, companion_class, level=6, char=None, personality=None):
        # `char` defaults to whatever RACE_CLASS_VISUALS says this
        # race+class combo looks like (the same table world/structures.py's
        # _spawn_tavern_patron() draws from) rather than a fixed 'C' --
        # a recruited patron should keep looking like the adventurer it
        # was in the tavern, not turn into a generic companion glyph.
        # Callers that already know the exact sprite (e.g. game.py's
        # recruit_combat_companion(), reusing the patron's own .char)
        # can still pass it through explicitly.
        if char is None:
            visual = RACE_CLASS_VISUALS.get((getattr(race, 'name', None), companion_class.name))
            char = visual[0] if visual else companion_class.name[0]

        # duration=0 -> permanent until dismissed or killed, same as
        # EscortCompanion; a recruited companion doesn't expire on a timer.
        super().__init__(x, y, char, name, color, owner, duration=0)

        # SummonedEntity.__init__ just set self.hp/self.max_hp to a
        # placeholder of 1, meant for stat-less summons that never call
        # _recalculate_stats() below. Clear it back to None here so that
        # first call sees old_hp=None and heals to the freshly computed
        # max_hp -- otherwise it reads the placeholder 1 as "real prior
        # damage to preserve" and clamps the companion to 1 HP forever,
        # even immediately after being recruited at full health.
        self.hp = None

        self.race = race
        self.companion_class = companion_class
        # Who this companion is when they open their mouth -- see
        # CompanionPersonality above. `personality=None` (the common
        # case: every existing call site that constructs a
        # CombatCompanion without naming one, e.g. game.py's
        # recruit_combat_companion()) rolls a random personality so
        # recruits don't all sound identical, without any caller needing
        # to change.
        self.personality = personality or random_personality()
        self.level = level
        self.current_xp = 0  # See gain_xp()/level_up() below
        self.blocks_movement = True  # Unlike EscortCompanion, a fighter takes up space
        self.can_swim = getattr(race, 'can_swim', False)
        self.active_status_effects = []  # AC/status-effect hooks expect this list to exist

        # Combat orders -- see CompanionStance. NEAREST matches
        # Imp/Celestial's existing hardcoded behavior, so a freshly
        # recruited companion behaves like every other combat summon
        # already does until the player changes it via COMPANION_MENU.
        self.stance = CompanionStance.NEAREST

        # Party morale -- see CompanionMood above. Starts NEUTRAL; only
        # set_mood()/recover_mood() (below) are meant to change it, so
        # combat/decay effects (added in a later phase) always see a
        # value from MOOD_ORDER rather than an arbitrary string.
        self.mood = CompanionMood.NEUTRAL
        self.mood_recovery_timer = 0

        # Downed state -- a hit that would kill this companion drops
        # them to 0 HP and unconscious instead (see take_damage()),
        # mirroring Player.is_dying, so the party has a chance to
        # revive them (a Cleric's cast_revive(), or their own death
        # saves in _take_downed_turn()) before they're lost for good.
        self.is_downed = False
        self.death_rotation = None
        self.stabilized = False
        self.death_save_successes = 0
        self.death_save_failures = 0

        # Cooldown (in turns) before this companion's next cast_heal() --
        # set to HEAL_COOLDOWN_TURNS whenever a heal lands, ticked down in
        # take_turn(), so a Cleric can't just spam heal every single turn.
        self.heal_cooldown = 0
        self.revive_cooldown = 0

        # Set by dismiss() -- a dismissed companion stays in the world
        # (see dismiss()/_leave_party()) but is no longer part of the
        # party, so combat AI and the companion menu treat it like any
        # other bystander from then on; take_turn() instead runs it
        # through an NPCBehavior schedule (see _take_dismissed_turn()).
        self.dismissed = False
        self.post = None
        self.home = None
        self.wander_bounds = None
        self.schedule = DEFAULT_SCHEDULE
        self.behavior_state = NPCBehavior.WANDERING
        self._travel_target = None
        self._travel_path = None
        self._travel_path_target = None
        self._debug_path = None
        self._companion_path = None
        self._companion_path_target = None
        self._wander_cooldown = 0

        # -- Ability scores (base values; apply_race() below adds racial bonuses) --
        self.strength = companion_class.ability_scores["strength"]
        self.dexterity = companion_class.ability_scores["dexterity"]
        self.constitution = companion_class.ability_scores["constitution"]
        self.intelligence = companion_class.ability_scores["intelligence"]
        self.wisdom = companion_class.ability_scores["wisdom"]
        self.charisma = companion_class.ability_scores["charisma"]
        self.primary_stat = companion_class.primary_stat

        # -- Proficiencies / darkvision / resistances -- attributes
        # Race.apply_traits() writes to directly (see races.py); these
        # must exist before apply_race() runs, exactly like Player.__init__
        # sets them up before character creation calls apply_traits().
        self.class_weapon_proficiencies = list(companion_class.weapon_proficiencies)
        self.class_armor_proficiencies = list(companion_class.armor_proficiencies)
        self.weapon_proficiencies = self.class_weapon_proficiencies.copy()
        self.armor_proficiencies = self.class_armor_proficiencies.copy()
        self.darkvision_radius = 0
        self.damage_resistances = []
        # Race.apply_traits() writes racial cantrips (Fire Bolt, Mage Hand,
        # ...) directly into this dict (see races.py's HighElf/Mephistopheles
        # Tiefling) -- must exist before apply_race() runs, same reasoning
        # as the proficiency lists above. A companion has no way to cast
        # these yet (see CompanionClass.focus's docstring on spellcasting),
        # but apply_traits() still needs somewhere to record that the
        # companion knows them.
        self.abilities = {}

        # -- Equipment -- straight from the class definition, same slots
        # player.py's Fighter/Rogue equip directly onto self.
        self.equipped_weapon = companion_class.weapon
        self.equipped_armor = companion_class.armor
        self.equipped_off_hand = companion_class.off_hand
        self.equipped_boots = companion_class.boots
        self.equipped_accessory1 = None
        self.equipped_accessory2 = None
        self.equipped_helmet = None
        self.equipped_focus = companion_class.focus

        # -- Combat style / ranged-specific state --
        self.combat_style = companion_class.combat_style
        self.attack_range = companion_class.attack_range
        #: None -- no ammo to track (melee, or a ranged caster like
        #: Wizard firing spells instead of arrows). Otherwise the item
        #: name drawn from the owner's (the player's) own inventory --
        #: see _ammo_count()/_consume_ammo(). A companion keeps no
        #: private ammo pool of its own.
        self.ammo_item_name = companion_class.ammo_item_name

        self.saving_throw_proficiencies = companion_class.saving_throw_proficiencies

        self.hit_die = companion_class.hit_die
        # Same +2-at-1/+1-per-4-levels progression Player's proficiency
        # bonus follows -- kept local rather than imported for the same
        # "no dependency on player.py" reasoning as the formulas below.
        self.proficiency_bonus = 1 + max(0, (self.level - 1) // 4)

        # HP/AC/attack derived below, once ability scores are final.
        self._recalculate_stats()

    # -- race application (see class docstring for call order) --------------

    def apply_race(self, game_instance):
        """
        Apply racial ability-score bonuses, resistances, darkvision, and
        proficiencies via the *same* Race.apply_traits() every playable
        character uses, then recompute derived stats since ability
        scores may have just changed.
        """
        self.race.apply_traits(self, game_instance)
        self._recalculate_stats()

    def grant_starting_ammo(self, game_instance):
        """
        Seed the owner's (the player's) shared inventory with a stack of
        this companion's ammo type on recruitment, so a newly-joined
        Ranger doesn't show up sharing a quiver that's already empty --
        see _ammo_count()/_consume_ammo(). No-op for a companion that
        doesn't use ammo, or for an ammo_item_name with no known item
        template (AMMO_ITEM_TEMPLATES).
        """
        if self.ammo_item_name is None:
            return
        template = AMMO_ITEM_TEMPLATES.get(self.ammo_item_name)
        inventory = getattr(self.owner, "inventory", None)
        if template is None or inventory is None:
            return
        inventory.add_item(clone_item(template, count=template.max_stack))
        game_instance.message_log.add_message(
            f"{self.name} shares a stack of {self.ammo_item_name.lower()}s with you.", self.color
        )

    # -- derived stats ---------------------------------------------------
    # Small local copies of player.py's formulas, kept independent of
    # player.py on purpose -- see module docstring.

    def get_ability_modifier(self, score):
        return (score - 10) // 2

    def get_saving_throw_bonus(self, ability_name):
        attribute_name = self._ability_name_map.get(ability_name.upper())
        if not attribute_name:
            raise ValueError(f"Invalid ability name for saving throw: {ability_name}")
        ability_score = getattr(self, attribute_name)
        modifier = self.get_ability_modifier(ability_score)

        if self.saving_throw_proficiencies.get(ability_name.upper(), False):
            return modifier + self.proficiency_bonus
        return modifier

    def make_saving_throw(self, ability_name, dc, game_instance):
        d20_roll = random.randint(1, 20)
        save_bonus = self.get_saving_throw_bonus(ability_name)
        save_total = d20_roll + save_bonus
        print(f"DEBUG: {self.name} {ability_name} Save: Roll={d20_roll}, Bonus={save_bonus}, Total={save_total}, DC={dc}") # ADD THIS

        game_instance.message_log.add_message(
            f"{self.name} make a {ability_name} saving throw: {d20_roll} + {save_bonus} = {save_total} (DC {dc})",
            (150, 200, 255)
        )

        if save_total >= dc:
            game_instance.message_log.add_message(
                f"Your {ability_name} save succeeds!",
                (100, 255, 100)
            )
            return True
        else:
            game_instance.message_log.add_message(
                f"Your {ability_name} save fails!",
                (255, 100, 100)
            )
            return False

    def add_status_effect(self, effect_name, duration, game_instance, source=None):
        """Adds a status effect to the player."""
        new_effect = None
        
        if effect_name == "Poisoned":
            new_effect = Poisoned(duration, source)
        
        elif effect_name == "AcidBurned":
            new_effect = AcidBurned(duration, source)
        
        elif effect_name == "Burning":
            new_effect = Burning(duration, source)   
        
        elif effect_name == "CurseOfBlindness":
            new_effect = CurseOfBlindness(duration)  

        elif effect_name == "CurseOfRot":
            new_effect = CurseOfRot(duration)

        elif effect_name == "CurseOfWeakness":
            new_effect = CurseOfWeakness(duration)

        elif effect_name == "BlessingOfStrength":
            new_effect = BlessingOfStrength(duration)

        elif effect_name == "BlessingOfFortitude":
            new_effect = BlessingOfFortitude(duration)

        elif effect_name == "BlessingOfBloodlust":
            new_effect = BlessingOfBloodlust(duration)

        elif effect_name == "BlessingOfAgility":
            new_effect = BlessingOfAgility(duration)

        elif effect_name == "PowerAttackBuff":
            new_effect = PowerAttackBuff(duration)
        
        elif effect_name == "DivineStrikeBuff":
            new_effect = DivineStrikeBuff(duration)

        elif effect_name == "PreciseStrikeBuff":
            new_effect = PreciseStrikeBuff(duration)

        elif effect_name == "HunterMarkBuff":
            new_effect = HunterMarkBuff(duration)
        
        elif effect_name == "Prepared":
            new_effect = Prepared(duration)
        
        elif effect_name == "FleetFooted":
            new_effect = FleetFooted(duration)
        
        elif effect_name == "AppliedToxins":
            new_effect = AppliedToxins(duration)
        
        elif effect_name == "CunningActionDashBuff":
            new_effect = CunningActionDashBuff(duration)
        
        elif effect_name == "EvasionBuff":
            new_effect = EvasionBuff(duration)          

        elif effect_name == "Guard":
            guard_bonus = getattr(source, 'ac_bonus', 5)
            new_effect = GuardBuff(duration, ac_bonus=guard_bonus, source=source)
        
        elif effect_name == "ParryBuff":
            parry_bonus = getattr(source, 'ac_bonus', 3)
            new_effect = ParryBuff(duration, ac_bonus=parry_bonus, source=source)

        elif effect_name == "Torchlight":
            new_effect = Torchlight(duration)
        
        elif effect_name == "ActionSurgeEffect":
            new_effect = ActionSurgeEffect(duration)
        
        elif effect_name == "Hidden":
            new_effect = Hidden(duration)

        elif effect_name == "SpotTrapsEffect":
            new_effect = SpotTrapsEffect(duration)

        elif effect_name == "DetectMagicEffect":
            new_effect = DetectMagicEffect(duration)

        elif effect_name == "Restrained":
            # `source` is the MonsterAbility instance that applied this
            # (see monster_abilities.py's Webbed), same convention as
            # "Guard"/"ParryBuff" above reading their bonus straight off
            # the ability object.
            escape_dc = getattr(source, 'dc', 12)
            new_effect = Restrained(duration, source=source, escape_dc=escape_dc)

        elif effect_name == "Frightened":
            new_effect = Frightened(duration, source=source)

        if new_effect:
            for existing_effect in self.active_status_effects:
                if type(existing_effect) is type(new_effect):
                    existing_effect.turns_left = new_effect.duration
                    game_instance.message_log.add_message(f"{self.name}'s {new_effect.name} effect is refreshed.", (200, 200, 255))
                    return
            self.active_status_effects.append(new_effect)
            print(f"DEBUG: {effect_name} successfully added to {self.name}.") # ADD THIS            
        else:
            game_instance.message_log.add_message(f"Warning: Attempted to add unknown status effect: {effect_name}", (255, 0, 0))
            print(f"Warning: Attempted to add unknown status effect: {effect_name}")


    def _recalculate_stats(self):
        """
        Recompute HP, AC, and attack/damage bonuses from current ability
        scores and equipment. Called once at construction and again
        after apply_race() changes ability scores.
        """
        con_modifier = self.get_ability_modifier(self.constitution)
        average_roll = (self.hit_die // 2) + 1
        max_hp = self.hit_die + con_modifier
        if self.level > 1:
            max_hp += (self.level - 1) * (average_roll + con_modifier)
        for accessory in (self.equipped_accessory1, self.equipped_accessory2):
            if accessory:
                max_hp += accessory.hp_bonus

        # Preserve current damage across a recalculation -- apply_race()
        # running mid-fight (it never does today, but nothing prevents a
        # future level-up call from reusing this) should never top a
        # companion back up to full just because max HP changed.
        old_hp = getattr(self, 'hp', None)
        self.max_hp = max(1, max_hp)
        self.hp = self.max_hp if old_hp is None else min(old_hp, self.max_hp)

        base_ac = 10 + self.get_ability_modifier(self.dexterity)
        if self.equipped_armor:
            base_ac += self.equipped_armor.ac_bonus + self.proficiency_penalty(self.equipped_armor)
        if self.equipped_off_hand:
            base_ac += self.equipped_off_hand.ac_bonus
        if self.equipped_helmet:
            base_ac += self.equipped_helmet.ac_bonus + self.proficiency_penalty(self.equipped_helmet)
        if self.equipped_boots:
            base_ac += self.equipped_boots.ac_bonus + self.proficiency_penalty(self.equipped_boots)
        for accessory in (self.equipped_accessory1, self.equipped_accessory2):
            if accessory:
                base_ac += accessory.ac_bonus
        self.armor_class = base_ac

        primary_score = getattr(self, self.primary_stat)
        primary_modifier = self.get_ability_modifier(primary_score)
        self.attack_power = primary_modifier
        self.attack_bonus = primary_modifier + self.proficiency_bonus
        if self.equipped_weapon:
            self.attack_power += self.equipped_weapon.damage_modifier
            self.attack_bonus += self.equipped_weapon.attack_bonus
            weapon_penalty = self.proficiency_penalty(self.equipped_weapon)
            self.attack_power += weapon_penalty
            self.attack_bonus += weapon_penalty
        for accessory in (self.equipped_accessory1, self.equipped_accessory2):
            if accessory:
                self.attack_bonus += accessory.attack_bonus
                self.attack_power += accessory.damage_bonus
        # Every equipment slot in items.py -- not just weapons -- carries
        # its own attack_bonus (a heavier shield or plate armor imposes a
        # penalty; studded leather grants a small bonus; see
        # round_shield/half_plate_armor/studded_leather_armor in
        # items.py). Folding all of them in here is what makes a Cleric's
        # round_shield, or a heavier armor choice, actually matter.
        for slot in (self.equipped_armor, self.equipped_off_hand, self.equipped_helmet, self.equipped_boots):
            if slot:
                self.attack_bonus += slot.attack_bonus
        # Companions don't have real spellcasting yet (see
        # CompanionClass.focus's docstring) -- a caster's focus item
        # still just nudges its ordinary weapon attack rather than
        # unlocking spells, until that system exists.
        if self.equipped_focus:
            self.attack_bonus += self.equipped_focus.spell_bonus

    # -- equipment management (party menu) ------------------------------------

    EQUIPMENT_SLOTS = {
        "weapon": "equipped_weapon",
        "armor": "equipped_armor",
        "off_hand": "equipped_off_hand",
        "helmet": "equipped_helmet",
        "boots": "equipped_boots",
        "accessory1": "equipped_accessory1",
        "accessory2": "equipped_accessory2",
        "focus": "equipped_focus",
    }

    @staticmethod
    def equipment_slot_for(item):
        if isinstance(item, Weapon):
            return "weapon"
        if isinstance(item, Helmet):
            return "helmet"
        if isinstance(item, Boots):
            return "boots"
        if isinstance(item, FocusItem):
            return "focus"
        if isinstance(item, Accessory):
            return "accessory"
        if isinstance(item, Armor):
            return "armor"
        if isinstance(item, OffHand) and item.name.lower() != "torch":
            return "off_hand"
        return None

    @staticmethod
    def _category_of(item, categories):
        name = item.name.lower().replace(" ", "")
        for category, names in categories.items():
            if name in [n.lower().replace(" ", "") for n in names]:
                return category
        return None

    def check_equip(self, item):
        """Return (slot, None) if this companion can use `item`, else (None, reason)."""
        slot = self.equipment_slot_for(item)
        if slot is None:
            return None, "not wearable by a companion"

        if slot == "accessory":
            if self.equipped_accessory1 is None:
                return "accessory1", None
            if self.equipped_accessory2 is None:
                return "accessory2", None
            return None, "both accessory slots are occupied"

        if slot == "weapon":
            is_bow = (getattr(item, "category", None) or "").lower() == "bow"
            if is_bow != (self.ammo_item_name is not None):
                return None, "doesn't suit its fighting style"
            if item.is_two_handed and self.equipped_off_hand:
                return None, "free the off-hand first"
        elif slot == "off_hand":
            if self.equipped_weapon and self.equipped_weapon.is_two_handed:
                return None, "two-handed weapon equipped"
        return slot, None

    def _is_default_gear(self, item):
        cls = self.companion_class
        return any(
            default is not None and default.name == item.name
            for default in (cls.weapon, cls.armor, cls.off_hand, cls.boots, cls.focus)
        )

    def is_proficient_with(self, item):
        if self._is_default_gear(item):
            return True
        slot = self.equipment_slot_for(item)
        if slot == "weapon":
            proficiencies = set(self.weapon_proficiencies) | set(self.class_weapon_proficiencies)
            if self._category_of(item, WEAPON_CATEGORIES) in proficiencies:
                return True
            name = item.name.lower().replace(" ", "")
            return any(p.lower().replace(" ", "") in name for p in proficiencies)
        if slot in ("armor", "helmet", "boots"):
            category = self._category_of(item, ARMOR_CATEGORIES)
            return category is None or category in (self.armor_proficiencies + self.class_armor_proficiencies)
        return True

    def proficiency_penalty(self, item):
        if item is None or self.is_proficient_with(item):
            return 0
        if self.equipment_slot_for(item) == "weapon":
            return NONPROFICIENT_WEAPON_PENALTY
        return NONPROFICIENT_ARMOR_PENALTY

    def equip_note(self, item):
        penalty = self.proficiency_penalty(item)
        if not penalty:
            return None
        if self.equipment_slot_for(item) == "weapon":
            return f"Not proficient: {penalty} attack & damage"
        return f"Not proficient: {penalty} AC"

    def equip_item(self, item, game_instance):
        slot, reason = self.check_equip(item)
        log = game_instance.message_log
        if slot is None:
            log.add_message(f"{self.name} can't use {item.name}: {reason}.", (255, 100, 100))
            return False

        inventory = game_instance.player.inventory
        attr = self.EQUIPMENT_SLOTS[slot]
        previous = getattr(self, attr)
        inventory.remove_item(item)
        if previous is not None:
            inventory.add_item(clone_item(previous))
            log.add_message(f"{self.name} unequips {previous.name}.", (150, 150, 150))
        setattr(self, attr, item)
        self._recalculate_stats()
        log.add_message(f"{self.name} equips {item.name}.", self.color)
        note = self.equip_note(item)
        if note:
            log.add_message(f"{item.name}: {note}.", (255, 100, 100))
        return True

    def unequip_slot(self, slot, game_instance):
        attr = self.EQUIPMENT_SLOTS.get(slot)
        item = getattr(self, attr, None) if attr else None
        if item is None:
            return False

        inventory = game_instance.player.inventory
        if len(inventory.items) >= inventory.capacity:
            game_instance.message_log.add_message("Your inventory is full.", (255, 100, 100))
            return False

        setattr(self, attr, None)
        inventory.add_item(clone_item(item))
        self._recalculate_stats()
        game_instance.message_log.add_message(f"{self.name} unequips {item.name}.", (150, 150, 150))
        return True

    # -- experience / leveling --------------------------------------------
    # Mirrors Player.get_next_level_xp_threshold()/gain_xp()/level_up()
    # (player.py) in shape, but stays a local, independent copy for the
    # same reason _recalculate_stats() does above -- a companion levels
    # up on its own XP total, earned from its own kills (see
    # _resolve_attack() below), not the player's.

    def get_next_level_xp_threshold(self):
        next_level = self.level + 1
        if next_level > 20:
            return float('inf')
        return COMPANION_XP_PROGRESSION.get(next_level, float('inf'))

    def gain_xp(self, amount, game_instance=None):
        self.current_xp += amount
        while self.level < 20 and self.current_xp >= self.get_next_level_xp_threshold():
            self.level_up(game_instance)

    def level_up(self, game_instance=None):
        if self.level >= 20:
            return

        self.level += 1
        self.proficiency_bonus = 1 + max(0, (self.level - 1) // 4)

        # HP/AC/attack all derive from level via proficiency_bonus and
        # the hit-die progression in _recalculate_stats() -- recomputing
        # there (rather than duplicating the formulas here) keeps this
        # in lockstep with __init__/apply_race()'s own calls to it.
        self._recalculate_stats()
        self.hp = self.max_hp  # Heal to full on level up, matching Player.level_up()

        if game_instance:
            game_instance.message_log.add_message(
                f"{self.name} reaches level {self.level}!", self.color
            )
            if self.personality.level_up_line:
                game_instance.message_log.add_message(
                    f'{self.name}: "{self.personality.level_up_line}"', self.color
                )

    # -- mood ---------------------------------------------------------------
    # Combat effects (attack penalty, Angry mutiny chance) and decay/rest
    # recovery land in a later pass -- this is just the state machine they
    # will drive: set_mood() only ever escalates, recover_mood() only ever
    # improves, so no caller can accidentally clobber a worse mood with a
    # better one (e.g. a second death while already Sad correctly pushes
    # to Angry instead of no-op'ing).

    def set_mood(self, mood, game_instance=None):
        """Move to `mood` if it's more severe than the current one;
        otherwise a no-op. Logs the transition when it actually happens."""
        if MOOD_ORDER.index(mood) <= MOOD_ORDER.index(self.mood):
            return
        self.mood = mood
        self.mood_recovery_timer = 0
        if game_instance:
            game_instance.message_log.add_message(
                f"{self.name}'s mood darkens to {self.mood}.", self.color
            )

    def recover_mood(self, game_instance=None):
        """Step one tier back toward NEUTRAL. No-op if already NEUTRAL."""
        current_index = MOOD_ORDER.index(self.mood)
        if current_index == 0:
            return
        self.mood = MOOD_ORDER[current_index - 1]
        self.mood_recovery_timer = 0
        if game_instance:
            game_instance.message_log.add_message(
                f"{self.name}'s mood eases to {self.mood}.", self.color
            )

    @property
    def effective_attack_bonus(self):
        """self.attack_bonus minus the current mood's penalty (see
        MOOD_ATTACK_PENALTY) -- what attack_enemy()/ranged_attack_enemy()/
        melee_scuffle() actually roll against, so a Sad or Angry companion
        visibly fights worse without touching the underlying gear-derived
        attack_bonus itself."""
        return self.attack_bonus + MOOD_ATTACK_PENALTY.get(self.mood, 0)

    def _attempt_mutiny(self, game_instance):
        """While Angry, a small per-turn chance to turn on the owner
        instead of taking a normal turn. Returns True if the mutiny
        happened (hit or miss) so take_turn() knows to stop there.

        Deliberately doesn't reuse _resolve_attack(): that method's
        kill-handling branch assumes a Monster target and calls
        target.die(game_instance, killer=...), which doesn't match
        Player.die()'s own no-argument signature. Simpler and safer to
        roll this by hand and clamp the owner's HP to a minimum of 1 --
        a mutinous companion is a combat penalty, not a death sentence.
        """
        if random.random() > MOOD_MUTINY_CHANCE:
            return False

        owner = self.owner
        d20_roll = random.randint(1, 20)
        attack_total = d20_roll + self.effective_attack_bonus
        target_ac = getattr(owner, 'armor_class', 10)

        game_instance.message_log.add_message(
            f"{self.name} turns on you, seething with anger!", (255, 80, 80)
        )
        game_instance.message_log.add_message(
            f"{self.name} attacks: [{d20_roll}] + [{self.effective_attack_bonus}] (Attack Bonus) "
            f"= {attack_total} vs AC {target_ac}!", self.color
        )

        if attack_total >= target_ac:
            dice = self.equipped_weapon.damage_dice if self.equipped_weapon else "1d4"
            raw_damage = self._roll_dice(dice) + self.attack_power
            safe_damage = max(0, min(raw_damage, owner.hp - 1))
            if safe_damage > 0:
                owner.take_damage(safe_damage, game_instance, damage_type=self.companion_class.damage_type)
                game_instance.message_log.add_message(
                    f"{self.name}'s blow lands for {safe_damage} damage!", (255, 80, 80)
                )
                game_instance.floating_texts.append(FloatingText(owner.x, owner.y, str(safe_damage), (255, 0, 0)))
            else:
                game_instance.message_log.add_message(
                    f"{self.name}'s blow is pulled at the last moment.", (255, 80, 80)
                )
        else:
            game_instance.message_log.add_message(f"{self.name}'s attack misses!", (150, 150, 150))

        return True

    # -- combat orders (wired to the AI in the next pass) --------------------

    def set_stance(self, stance, game_instance):
        self.stance = stance
        game_instance.message_log.add_message(
            f"{self.name} readies to fight ({stance}).", self.color
        )

    def _ammo_count(self):
        """
        How many rounds of this companion's ammo type the owner (the
        player) is currently carrying -- companions have no private
        quiver of their own, they draw straight from the shared party
        inventory. Returns None for a companion that doesn't use ammo
        at all (melee, or a caster like Wizard firing spells).
        """
        if self.ammo_item_name is None:
            return None
        inventory = getattr(self.owner, "inventory", None)
        if inventory is None:
            return 0
        return sum(
            item.count for item in inventory.items
            if getattr(item, "name", "") == self.ammo_item_name
        )

    def _consume_ammo(self):
        """Remove one round of this companion's ammo from the owner's
        inventory, mirroring the use_one()/remove_item() pattern items.py
        already uses for stackables. Returns the remaining count."""
        inventory = getattr(self.owner, "inventory", None)
        if inventory is not None:
            for item in inventory.items:
                if getattr(item, "name", "") == self.ammo_item_name:
                    if not item.use_one():
                        inventory.remove_item(item)
                    break
        return self._ammo_count()

    def _has_ammo(self):
        """
        Whether this companion is currently able to fire a ranged
        attack. `ammo_item_name is None` means "no ammo to track" -- a
        Wizard loosing spells from a staff rather than physical arrows --
        which should always be able to shoot, not read as permanently
        out. A companion with an ammo_item_name is only able to fire
        while the player's inventory still holds at least one.
        """
        return self.ammo_item_name is None or self._ammo_count() > 0

    # -- turn AI: targeting -------------------------------------------------

    def _gather_enemies(self, game_instance, max_distance, require_los=False):
        """
        Every living Monster within `max_distance` tiles (Chebyshev,
        same as Imp/Celestial). Combat companions -- like every other
        combat summon in summons.py -- only ever fight Monster
        instances, never NPCs (shopkeepers, escort companions, other
        combat companions, ...), even if one happens to block movement.

        Still-PASSIVE monsters (see monster.py's Disposition) are excluded
        -- a companion won't pick a fight with something that hasn't
        turned hostile yet. Once a monster provokes (or its group does),
        its disposition flips to AGGRESSIVE and it becomes fair game here.

        `require_los=True` additionally drops anything not in direct
        line of sight (see game.check_line_of_sight()) -- used wherever
        this list feeds into chasing/approaching, so a companion never
        beelines for an enemy it can detect through a wall but can't
        actually see, which is what left them pacing into the wall
        instead of routing around it.
        """
        enemies = []
        for entity in game_instance.entities:
            if entity is self or entity is self.owner or not getattr(entity, 'alive', False):
                continue
            if not isinstance(entity, Monster):
                continue
            if entity.disposition != Disposition.AGGRESSIVE:
                continue
            if not getattr(entity, 'blocks_movement', False):
                continue
            if _chebyshev_distance(self.x, self.y, entity.x, entity.y) > max_distance:
                continue
            if require_los and not game_instance.check_line_of_sight(self.x, self.y, entity.x, entity.y):
                continue
            enemies.append(entity)
        return enemies

    def _select_target(self, candidates):
        """
        Pick one enemy out of `candidates` according to the player's
        current order (see CompanionStance / game.py's COMPANION_MENU).
        Callers are responsible for not calling this under
        CompanionStance.PASSIVE, and for pre-filtering `candidates` to
        whatever range/LOS/ammo constraints matter for the situation
        (adjacency for melee, range+LOS+ammo for a ranged shot, ...).
        """
        if not candidates:
            return None
        if self.stance == CompanionStance.WEAKEST:
            return min(candidates, key=lambda e: e.hp)
        if self.stance == CompanionStance.FARTHEST:
            return max(candidates, key=lambda e: _chebyshev_distance(self.x, self.y, e.x, e.y))
        if self.stance == CompanionStance.PROTECT:
            return min(candidates, key=lambda e: _chebyshev_distance(self.owner.x, self.owner.y, e.x, e.y))
        # NEAREST is the default -- matches Imp/Celestial's existing
        # hardcoded tie-break, so a freshly recruited companion behaves
        # like every other combat summon until the player orders otherwise.
        return min(candidates, key=lambda e: _chebyshev_distance(self.x, self.y, e.x, e.y))

    # -- turn AI: movement --------------------------------------------------
    # Own copies of EscortCompanion's "steer first, path-find only if
    # that fails" split (see EscortCompanion._step_toward()'s docstring
    # for the performance reasoning) -- not inherited, since a combat
    # companion's collision rules differ (blocks_movement=True here, so
    # _is_free() doesn't need EscortCompanion's player/companion special
    # case; see that method's own docstring for why it needs one).

    def _is_free(self, x, y, game_map, game_instance):
        if not (0 <= x < game_map.width and 0 <= y < game_map.height):
            return False
        if not game_map.is_walkable(x, y):
            return False
        for entity in game_instance.entities:
            if entity is self:
                continue
            if entity.x == x and entity.y == y and getattr(entity, 'blocks_movement', False):
                return False
        return True

    def _step_toward(self, game_map, game_instance, target_x, target_y):
        """Cheap, search-free steering step toward (target_x, target_y),
        diagonal-first. Returns True if it moved. See
        EscortCompanion._step_toward() -- same algorithm."""
        if is_restrained(self):
            return False  # speed 0 -- see core/status_effects.py's Restrained

        dx = target_x - self.x
        dy = target_y - self.y
        step_x = (dx > 0) - (dx < 0)
        step_y = (dy > 0) - (dy < 0)

        cardinal_candidates = []
        if step_x != 0:
            cardinal_candidates.append((self.x + step_x, self.y))
        if step_y != 0:
            cardinal_candidates.append((self.x, self.y + step_y))
        if abs(dx) < abs(dy):
            cardinal_candidates.reverse()

        candidates = []
        if step_x != 0 and step_y != 0:
            candidates.append((self.x + step_x, self.y + step_y))
        candidates.extend(cardinal_candidates)

        for next_x, next_y in candidates:
            if self._is_free(next_x, next_y, game_map, game_instance):
                self.x, self.y = next_x, next_y
                return True
        return False

    def _clear_companion_path(self):
        self._companion_path = None
        self._companion_path_target = None
        self._debug_path = None
        self._follow_path_uses_followers = False

    def _pathfind_toward(self, game_map, game_instance, target_x, target_y, path_key=None):
        """A* fallback for when _step_toward() is blocked, reusing
        pathfinding.py's own entity-awareness (entities=/moving_entity=)
        rather than re-deriving blocked tiles by hand. Continues
        a valid cached route rather than recalculating the shortest path
        after every step."""
        if is_restrained(self):
            return False  # speed 0 -- see core/status_effects.py's Restrained

        route_key = path_key if path_key is not None else (target_x, target_y)
        if self._companion_path_target == route_key and self._companion_path:
            if self._companion_path[0] == (self.x, self.y) and len(self._companion_path) > 1:
                next_x, next_y = self._companion_path[1]
                if self._is_free(next_x, next_y, game_map, game_instance):
                    self.x, self.y = next_x, next_y
                    self._companion_path = self._companion_path[1:]
                    self._debug_path = self._companion_path
                    self._follow_path_uses_followers = False
                    return True
                if is_following_entity_at(self, next_x, next_y, game_instance):
                    if getattr(self, "_follow_path_uses_followers", False):
                        self._debug_path = self._companion_path
                        return False
                    self._clear_companion_path()
            self._clear_companion_path()
        elif self._companion_path:
            self._clear_companion_path()

        is_follow_route = (
            isinstance(path_key, tuple)
            and len(path_key) > 1
            and path_key[0] in ("owner", "follower")
        )
        if is_follow_route:
            if path_key[0] == "owner":
                target = self.owner
            else:
                target = next(
                    (
                        entity for entity in game_instance.following_npcs()
                        if id(entity) == path_key[1]
                    ),
                    self.owner,
                )
                if target is self:
                    target = self.owner
            blocking_entities = [
                entity for entity in game_instance.entities
                if not (
                    entity is not self
                    and getattr(entity, "follows_player", False)
                    and getattr(entity, "alive", True)
                    and not getattr(entity, "dismissed", False)
                )
            ]
            path = find_follow_path(
                self,
                target,
                game_map,
                game_instance,
                blocking_entities,
                lambda x, y: self._is_free(x, y, game_map, game_instance),
            )
        else:
            path = astar(
                game_map, (self.x, self.y), (target_x, target_y),
                entities=game_instance.entities, moving_entity=self,
                max_expansions=FOLLOWER_PATHFINDING_MAX_EXPANSIONS,
            )
        if not path or len(path) < 2:
            self._clear_companion_path()
            return False
        next_x, next_y = path[1]
        if not self._is_free(next_x, next_y, game_map, game_instance):
            if is_follow_route and is_following_entity_at(
                self, next_x, next_y, game_instance
            ):
                self._companion_path = path
                self._companion_path_target = route_key
                self._debug_path = path[1:]
                self._follow_path_uses_followers = True
                return False
            self._clear_companion_path()
            return False
        self.x, self.y = next_x, next_y
        self._companion_path = path[1:]
        self._companion_path_target = route_key
        self._debug_path = self._companion_path
        self._follow_path_uses_followers = False
        return True

    def _approach(self, game_map, game_instance, target_x, target_y, path_key=None):
        """Close the distance to (target_x, target_y) by one tile this
        turn -- shared by melee's "chase the nearest enemy", ranged's
        "close in for a shot", and _follow_owner() below. Range/LOS is
        re-checked fresh every turn by the caller, so a ranged
        companion that comes into range mid-approach simply stops
        advancing and starts shooting on its next turn instead."""
        route_key = path_key if path_key is not None else (target_x, target_y)
        if self._companion_path and self._companion_path_target == route_key:
            return self._pathfind_toward(
                game_map, game_instance, target_x, target_y, path_key=path_key
            )

        self._clear_companion_path()
        if self._step_toward(game_map, game_instance, target_x, target_y):
            return True
        return self._pathfind_toward(
            game_map, game_instance, target_x, target_y, path_key=path_key
        )

    def _kite_away_from(self, threat, game_map, game_instance):
        """Step away from an adjacent melee threat instead of standing
        still or closing in -- the one thing a ranged companion needs
        that melee never does. Implemented as _step_toward() aimed at
        the point directly opposite the threat, which reduces to
        "prefer whichever free tile increases the gap" without a
        separate steering algorithm."""
        mirror_x = self.x + (self.x - threat.x)
        mirror_y = self.y + (self.y - threat.y)
        return self._step_toward(game_map, game_instance, mirror_x, mirror_y)

    def _follow_owner(self, game_map, game_instance):
        """No enemies to fight -- catch up to the owner, same shape as
        EscortCompanion.take_turn()'s tail end."""
        target = game_instance.get_follow_target(self)
        update_follow_state(self, self.owner, target, self.FOLLOW_DISTANCE)
        if self.follow_state in ("recovering", "rejoining"):
            target = self.owner
        if _chebyshev_distance(self.x, self.y, target.x, target.y) <= self.FOLLOW_DISTANCE:
            self._clear_companion_path()
            reset_follow_failures(self, target)
            return
        path_key = (
            ("owner", id(target))
            if target is self.owner
            else ("follower", id(target))
        )
        reached_target = self._approach(
            game_map, game_instance, target.x, target.y, path_key=path_key
        )
        if reached_target:
            reset_follow_failures(self, target)
        elif (
            target is not self.owner
            and self._follow_path_failures >= FOLLOWER_PATH_FAILURE_LIMIT
        ):
            self._follow_target = self.owner
            self._clear_companion_path()
            self._approach(
                game_map,
                game_instance,
                self.owner.x,
                self.owner.y,
                path_key=("owner", id(self.owner)),
            )

    # -- turn AI: attacks -------------------------------------------------

    @staticmethod
    def _roll_dice(dice_str):
        """Parse a weapon's 'NdM' damage_dice string (items.py, e.g.
        '1d8', '2d4') and return the rolled total. Falls back to a flat
        1 if it's missing/malformed, so a bad data entry degrades a
        companion's turn instead of crashing it."""
        try:
            count, sides = dice_str.lower().split('d')
            return sum(random.randint(1, int(sides)) for _ in range(int(count)))
        except (AttributeError, ValueError):
            return 1

    def _resolve_attack(self, target, game_instance, attack_bonus, attack_power,
                         dice, damage_type, style="melee", verb=None, out_of_ammo_note=""):
        """
        Shared d20-vs-AC roll/damage/floating-text flow behind
        attack_enemy(), ranged_attack_enemy(), and melee_scuffle() --
        same shape as Imp.attack_enemy()/Celestial.attack_enemy(), just
        parameterized instead of copy-pasted three times.

        The attack-roll verb and the hit/miss follow-up line are drawn
        at random from DAMAGE_TYPE_FLAVOR[damage_type] (falling back to
        _DEFAULT_DAMAGE_FLAVOR for a damage_type that table doesn't
        cover), so a Wizard's "magic" attacks read differently from a
        Ranger's "piercing" ones -- and differently turn to turn, not
        just once. `style` ("melee" or "ranged") picks which verb pool
        to draw from, since the delivery reads very differently even
        for the same damage_type (Rogue's melee piercing dagger
        "stabs"; Ranger's ranged piercing arrow "looses a shot").

        Pass an explicit `verb` to bypass the table entirely --
        melee_scuffle() does this for its "out of ammo, fighting
        bare-handed" moment, which reads better as its own fixed line
        than as a random pick from the weapon's usual flavor.

        Unlike Imp/Celestial's own attack_enemy() (which adds
        attack_power to the *displayed* damage total without actually
        passing it to take_damage()), this applies the full
        dice-roll + attack_power to take_damage() so the number shown
        is the number actually taken.
        """
        flavor = DAMAGE_TYPE_FLAVOR.get(damage_type, _DEFAULT_DAMAGE_FLAVOR)
        if verb is None:
            verb_pool = flavor["ranged_verbs"] if style == "ranged" else flavor["melee_verbs"]
            verb = random.choice(verb_pool)

        if style == "melee":
            game_instance.start_attack_animation(self, target)
        else:
            projectile_kind = "magic" if self.ammo_item_name is None else "arrow"
            game_instance.start_projectile_animation(self, target, projectile_kind)

        d20_roll = random.randint(1, 20)
        attack_total = d20_roll + attack_bonus
        target_ac = getattr(target, 'armor_class', 10)

        game_instance.message_log.add_message(
            f"{self.name} {verb}: [{d20_roll}] + [{attack_bonus}] (Attack Bonus) "
            f"= {attack_total} vs AC {target_ac}!{out_of_ammo_note}", self.color
        )

        if attack_total >= target_ac:
            total_damage = self._roll_dice(dice) + attack_power
            damage_dealt = target.take_damage(total_damage, game_instance, damage_type=damage_type)
            hit_line = random.choice(flavor["hits"]).format(
                name=self.name, target=target.name, damage=damage_dealt
            )
            game_instance.message_log.add_message(hit_line, self.color)
            game_instance.floating_texts.append(FloatingText(target.x, target.y, "HIT!", (255, 255, 0)))
            game_instance.floating_texts.append(FloatingText(target.x, target.y - 0.5, str(damage_dealt), (255, 0, 0)))

            if not target.alive:
                # Route through the same die()/_notify_monster_killed()
                # pipeline game.py's own player-attack site uses (see
                # handle_player_action()) -- loot, death messages, and
                # story kill triggers all still need to happen for a
                # kill landed by a companion, exactly as they do for one
                # landed by the player. `killer=self.owner` (the player)
                # keeps that attribution identical to every other kill
                # site in the game. XP itself goes through game.py's
                # award_shared_xp() -- the whole party (player +
                # every active CombatCompanion, this one included)
                # gains XP from a kill regardless of which of them
                # actually landed it, not just this companion.
                xp_gained = target.die(game_instance, killer=self.owner)
                game_instance.award_shared_xp(xp_gained)
                game_instance._notify_monster_killed(target, killer=self.owner)
        else:
            miss_line = random.choice(flavor["misses"]).format(name=self.name, target=target.name)
            game_instance.message_log.add_message(miss_line, (150, 150, 150))
            game_instance.floating_texts.append(FloatingText(target.x, target.y, "MISS!", (150, 150, 150)))

    def attack_enemy(self, target, game_instance):
        """Melee attack against an adjacent enemy, using this
        companion's own race/class-derived stats and equipped weapon."""
        dice = self.equipped_weapon.damage_dice if self.equipped_weapon else "1d4"
        self._resolve_attack(
            target, game_instance, self.effective_attack_bonus, self.attack_power,
            dice, self.companion_class.damage_type, style="melee",
        )

    def _drop_spent_ammo(self, x, y, game_instance):
        """
        Leave one round of this companion's spent ammo on the ground at
        the shot's target tile, same physical-arrow behavior as the
        player's own ranged shots -- see items.py's Item.on_drop() for
        the same x/y-then-items_on_ground placement pattern. No-op if
        this ammo type has no known item template (AMMO_ITEM_TEMPLATES).
        """
        template = AMMO_ITEM_TEMPLATES.get(self.ammo_item_name)
        if template is None:
            return
        spent = clone_item(template, count=1)
        spent.x = x
        spent.y = y
        game_instance.game_map.items_on_ground.append(spent)

    def _nearest_ground_item(self, game_instance):
        chest_types = (Chest, IndoorChest, OutdoorChest)
        candidates = [
            item for item in game_instance.game_map.items_on_ground
            if isinstance(item, Item)
            and not getattr(item, "dropped_by_player", False)
            and (not isinstance(item, chest_types) or not getattr(item, "opened", False))
            and (isinstance(item, chest_types) or self._should_collect_item(item))
            and _chebyshev_distance(self.x, self.y, item.x, item.y) <= self.AMMO_PICKUP_RADIUS
            and _chebyshev_distance(self.owner.x, self.owner.y, item.x, item.y) <= self.LEASH_DISTANCE
        ]
        if not candidates:
            return None
        # Keep ammunition available for ranged companions, then gather
        # food before incidental loot. All companions can help replenish
        # the party's shared inventory.
        def priority(item):
            name = getattr(item, "name", "").lower()
            if isinstance(item, chest_types):
                return -1
            if self._category_of(item, WEAPON_CATEGORIES) == "Ammunition":
                return 0
            if isinstance(item, Food):
                return 1
            return 2

        return min(
            candidates,
            key=lambda item: (priority(item), _chebyshev_distance(self.x, self.y, item.x, item.y)),
        )

    def _should_collect_item(self, item):
        """Food and ammunition are universal pickups; other gear must
        match this companion's class proficiency and combat style."""
        if isinstance(item, Food):
            return True      
        if self._category_of(item, WEAPON_CATEGORIES) == "Ammunition" or self._category_of(item, WEAPON_CATEGORIES) == "Torch":
            return True

        slot = self.equipment_slot_for(item)
        if slot is None:
            return False
        usable, _reason = self.check_equip(item)
        return usable is not None and self.is_proficient_with(item)

    def _collect_spent_ammo(self, game_map, game_instance):
        """
        With no hostile monster within DETECTION_RADIUS, walk to nearby
        ground loot and put it in the owner's shared inventory. Every
        companion can gather loot; arrows and food take priority. Loot
        stays within LEASH_DISTANCE of the owner. Returns True if the
        companion moved or picked something up this turn.
        """
        if self._ammo_pickup_cooldown > 0:
            self._ammo_pickup_cooldown -= 1
            return False
        if self._gather_enemies(game_instance, max_distance=self.DETECTION_RADIUS):
            return False

        item = self._nearest_ground_item(game_instance)
        if item is None:
            return False

        if (self.x, self.y) != (item.x, item.y):
            if self._approach(game_map, game_instance, item.x, item.y):
                return True
            self._ammo_pickup_cooldown = self.AMMO_PICKUP_RETRY_TURNS
            return False

        if isinstance(item, (Chest, IndoorChest, OutdoorChest)):
            self._open_ground_chest(item, game_instance)
            return True

        inventory = getattr(self.owner, "inventory", None)
        if inventory is None or not inventory.add_item(item):
            self._ammo_pickup_cooldown = self.AMMO_PICKUP_RETRY_TURNS
            return False

        item.owner = self.owner
        game_instance.game_map.items_on_ground.remove(item)
        if getattr(item, "name", "").lower() == "arrow" and hasattr(self.owner, "update_arrow_shot_ability"):
            self.owner.update_arrow_shot_ability()
        game_instance.message_log.add_message(
            f"{self.name} picks up the {item.name} for the party.", self.color
        )
        game_instance.update_fov()
        return True

    def _open_ground_chest(self, chest, game_instance):
        """Open nearby chests through the player's shared inventory."""
        player = self.owner
        if isinstance(chest, LockedChest) and chest.is_locked:
            tools = next(
                (item for item in player.inventory.items
                 if isinstance(item, Tools) and item.name == "Thieves' Tools"),
                None,
            )
            if tools is None:
                game_instance.message_log.add_message(
                    f"{self.name} braces to smash the locked chest!", self.color
                )
                game_instance._handle_smash_chest(chest, smasher=self)
                return

            roll = random.randint(1, 20)
            dex_mod = self.get_ability_modifier(self.dexterity)
            total = roll + dex_mod
            if total >= chest.LOCK_DC:
                game_instance.message_log.add_message(
                    f"{self.name} picks the lock! (rolled {roll}{dex_mod:+d} = {total} vs DC {chest.LOCK_DC})",
                    (255, 215, 0),
                )
                chest.is_locked = False
            else:
                game_instance.message_log.add_message(
                    f"{self.name} fails to pick the lock. (rolled {roll}{dex_mod:+d} = {total} vs DC {chest.LOCK_DC})",
                    (200, 80, 80),
                )
                return

        chest.open(player, game_instance)

    def ranged_attack_enemy(self, target, game_instance):
        """Ranged attack against a target within attack_range and line
        of sight. Consumes one round of ammo from the owner's (the
        player's) inventory whether it hits or misses, same as a real
        shared quiver -- callers (see _take_ranged_turn) are expected to
        have already checked self._has_ammo(). A companion with
        ammo_item_name None (a caster like Wizard, firing spells rather
        than physical arrows) has nothing to consume, drop, or run out
        of, so all three steps are skipped for it."""
        note = ""
        remaining = None
        target_x, target_y = target.x, target.y
        if self.ammo_item_name is not None:
            remaining = self._consume_ammo()
            note = f" ({remaining} {self.ammo_item_name.lower()}(s) left)"
        dice = self.equipped_weapon.damage_dice if self.equipped_weapon else "1d4"
        self._resolve_attack(
            target, game_instance, self.effective_attack_bonus, self.attack_power,
            dice, self.companion_class.damage_type, style="ranged", out_of_ammo_note=note,
        )
        if self.ammo_item_name is not None:
            self._drop_spent_ammo(target_x, target_y, game_instance)
        if remaining == 0:
            game_instance.message_log.add_message(f"{self.name} is out of ammunition!", (255, 150, 150))

    def melee_scuffle(self, target, game_instance):
        """Unarmed fallback for a ranged companion that's out of ammo
        and cornered by an adjacent enemy -- fights bare-handed rather
        than standing there doing nothing. Strips the equipped weapon's
        own attack_bonus/damage_modifier back out (they represent the
        bow, which isn't being used here), leaving just the companion's
        raw ability/proficiency numbers. Keeps its own fixed verb rather
        than drawing from DAMAGE_TYPE_FLAVOR["bludgeoning"]'s usual
        pool -- "out of ammo, fighting bare-handed" is a distinct enough
        narrative beat to deserve its own line instead of blending in
        with a Cleric's mace flavor.
        """
        weapon = self.equipped_weapon
        penalty = self.proficiency_penalty(weapon)
        unarmed_bonus = self.effective_attack_bonus - (weapon.attack_bonus if weapon else 0) - penalty
        unarmed_power = max(0, self.attack_power - (weapon.damage_modifier if weapon else 0) - penalty)
        self._resolve_attack(
            target, game_instance, unarmed_bonus, unarmed_power,
            "1d4", "bludgeoning", verb="throws a desperate punch",
        )

    # -- downed state (unconscious at 0 HP) ----------------------------------

    def take_damage(self, amount, game_instance=None, damage_type=None):
        """
        Override: a hit that would drop this companion to 0 HP downs
        them instead of killing them outright, mirroring Player.is_dying
        so the party gets a chance to revive them (see _go_down(),
        _take_downed_turn(), and cast_revive() below) before they're lost
        for good. A hit landed while already downed finishes them off --
        no second chance at 0 HP once someone's already piling on.
        """
        if self.is_downed:
            self.hp = 0
            if game_instance:
                self.die(game_instance)
            else:
                self.alive = False
            return amount

        self.hp -= amount
        if self.hp <= 0:
            self.hp = 0
            self._go_down(game_instance)
        return amount

    def heal(self, amount):
        """Restore HP without reviving a downed companion."""
        if not self.alive or self.is_downed or amount <= 0:
            return 0

        old_hp = self.hp
        self.hp = min(self.max_hp, self.hp + amount)
        return self.hp - old_hp

    def _go_down(self, game_instance):
        self.is_downed = True
        self.death_rotation = 270
        self.stabilized = False
        self.death_save_successes = 0
        self.death_save_failures = 0
        if game_instance:
            game_instance.message_log.add_message(f"{self.name} goes down!", (255, 80, 80))
            game_instance.floating_texts.append(FloatingText(self.x, self.y, "DOWNED!", (255, 80, 80)))

    def _take_downed_turn(self, game_instance):
        """
        An unconscious companion's turn: roll a death save, same shape
        as a downed player's (d20 vs DC 10). Three successes and they
        stabilize -- no longer at risk of dying, but still unconscious
        until healed. Three failures and they die outright. A natural 1
        counts as two failures; a natural 20 snaps them back up with 1 HP.
        """
        if self.stabilized:
            return

        roll = random.randint(1, 20)
        if roll == 20:
            self.hp = 1
            self.is_downed = False
            game_instance.message_log.add_message(
                f"{self.name} sputters back to their feet!", (100, 255, 100)
            )
            return

        if roll == 1:
            self.death_save_failures += 2
        elif roll >= 10:
            self.death_save_successes += 1
        else:
            self.death_save_failures += 1

        if self.death_save_successes >= 3:
            self.stabilized = True
            game_instance.message_log.add_message(
                f"{self.name} stabilizes, but is still unconscious.", (200, 200, 255)
            )
        elif self.death_save_failures >= 3:
            self.hp = 0
            game_instance.message_log.add_message(
                f"{self.name} succumbs to their wounds...", (255, 80, 80)
            )
            self.die(game_instance)

    def attempt_revive(self, game_instance):
        """Roll to revive this downed companion; failure is permanent."""
        if not self.alive or not self.is_downed:
            return False

        roll = random.randint(1, 20)
        if roll >= 5:
            self.hp = 1
            self.alive = True
            self.is_downed = False
            self.stabilized = False
            self.death_save_successes = 0
            self.death_save_failures = 0
            game_instance.message_log.add_message(
                f"Revive check: {roll} (DC 5) -- {self.name} returns with 1 HP!",
                (100, 255, 100),
            )
            game_instance.floating_texts.append(
                FloatingText(self.x, self.y, "REVIVED!", (100, 255, 100))
            )
            return True

        game_instance.message_log.add_message(
            f"Revive check: {roll} (DC 5) -- you fail to save {self.name}.",
            (255, 80, 80),
        )
        self.die(game_instance)
        return False

    def _apply_heal(self, target, amount):
        """Restore HP to `target` (the player or a fellow companion),
        capped at their max_hp. Uses target.heal() when available;
        otherwise adjusts hp directly, so this works regardless of
        whether Player defines its own heal() method."""
        if amount <= 0:
            return 0
        if hasattr(target, "heal"):
            return target.heal(amount)
        old_hp = target.hp
        target.hp = min(getattr(target, "max_hp", target.hp), target.hp + amount)
        return target.hp - old_hp

    def cast_heal(self, target, game_instance):
        """
        A Cleric's mace-and-prayer heal: restores HP to a conscious
        `target`. Downed allies require the dedicated cast_revive().
        Amount scales with Wisdom -- CLERIC's primary stat -- the same
        way every other stat bonus in this file ties back to
        CompanionClass.primary_stat.
        """
        target_name = getattr(target, "name", "them")

        heal_modifier = max(0, self.get_ability_modifier(self.wisdom))
        heal_rolls = [random.randint(1, 8)]
        amount = sum(heal_rolls) + heal_modifier
        healed = self._apply_heal(target, amount)
        self.heal_cooldown = CLERIC_HEAL_COOLDOWN_TURNS

        game_instance.message_log.add_message(
            f"{self.name} rolls 1d8 for healing: {heal_rolls} + {heal_modifier} (Wisdom Modifier) = {amount}", (40, 200, 40)
        )
        game_instance.message_log.add_message(
            f"{self.name} murmurs a prayer over {target_name} -- {healed} HP restored.", self.color
        )
        game_instance.floating_texts.append(
            FloatingText(target.x, target.y, f"+{healed}", (100, 255, 100))
        )

    def cast_revive(self, target, game_instance):
        """Revive an incapacitated party member at half HP, once per cooldown."""
        if self.revive_cooldown > 0 or not getattr(target, "alive", False):
            return False

        companion_downed = isinstance(target, CombatCompanion) and target.is_downed
        player_downed = (
            target is self.owner
            and (
                getattr(target, "is_dying", False)
                or getattr(target, "is_stable", False)
            )
        )
        if not (companion_downed or player_downed):
            return False

        target.hp = max(1, target.max_hp // 2)
        if companion_downed:
            target.is_downed = False
            target.stabilized = False
            target.death_save_successes = 0
            target.death_save_failures = 0
        else:
            target._wake_up()

        self.revive_cooldown = CLERIC_REVIVE_COOLDOWN_TURNS
        game_instance.message_log.add_message(
            f"{self.name} uses Revive on {target.name}, restoring them to {target.hp} HP!",
            (100, 255, 100),
        )
        game_instance.floating_texts.append(
            FloatingText(target.x, target.y, f"+{target.hp}", (100, 255, 100))
        )
        return True

    # -- turn AI: cleric support ----------------------------------------------

    def _take_cleric_support_turn(self, game_map, game_instance):
        """
        A Cleric's turn priority ahead of the normal stance-driven combat
        AI: use the dedicated Revive on a downed/unconscious player first,
        then a downed ally, then (only if not personally under threat) top off
        whoever's hurt worst -- including the Cleric itself. Returns
        True if this handled the turn, False to fall through to
        _take_melee_turn()/_take_ranged_turn().

        Revive has its own long cooldown; routine healing continues to use
        heal_cooldown and cannot bring a downed companion back up.
        """
        player = self.owner
        player_incapacitated = getattr(player, "is_dying", False) or getattr(player, "is_stable", False)
        if player_incapacitated and getattr(player, "alive", True):
            if self.revive_cooldown > 0:
                return False
            return self._support_revive_target(player, game_map, game_instance)

        downed_allies = [
            companion for companion in getattr(game_instance, "combat_companions", [])
            if companion is not self
            and companion.alive
            and companion.is_downed
            and not companion.dismissed
        ]
        if downed_allies:
            if self.revive_cooldown > 0:
                return False
            nearest = min(downed_allies, key=lambda c: _chebyshev_distance(self.x, self.y, c.x, c.y))
            return self._support_revive_target(nearest, game_map, game_instance)

        if self.heal_cooldown > 0:
            return False

        if self._gather_enemies(game_instance, max_distance=1):
            return False  # under threat -- fight rather than heal

        # Everyone in the party is a fair heal target here -- the Cleric
        # itself included, so a hurt Cleric patches itself up rather than
        # fighting on low HP with a heal sitting unused. Any damage counts
        # (not just badly hurt) -- a Cleric tops the party off rather than
        # letting chip damage pile up between real emergencies.
        allies = [self, player] + list(getattr(game_instance, "combat_companions", []))
        hurt = [
            ally for ally in allies
            if getattr(ally, "alive", True)
            and not getattr(ally, "is_downed", False)
            and not getattr(ally, "is_dying", False)
            and not getattr(ally, "is_stable", False)
            and ally.hp < ally.max_hp
        ]
        if hurt:
            nearest = min(hurt, key=lambda a: _chebyshev_distance(self.x, self.y, a.x, a.y))
            return self._support_target(nearest, game_map, game_instance)

        return False

    def _support_revive_target(self, target, game_map, game_instance):
        """Use Revive when adjacent, otherwise move toward the downed ally."""
        if _chebyshev_distance(self.x, self.y, target.x, target.y) <= 1:
            return self.cast_revive(target, game_instance)
        return self._approach(game_map, game_instance, target.x, target.y)

    def _support_target(self, target, game_map, game_instance):
        """Heal `target` if already adjacent, otherwise close the
        distance -- shared tail end of _take_cleric_support_turn()'s
        three priorities."""
        if _chebyshev_distance(self.x, self.y, target.x, target.y) <= 1:
            self.cast_heal(target, game_instance)
            return True
        return self._approach(game_map, game_instance, target.x, target.y)

    # -- turn AI: top level -------------------------------------------------

    def take_turn(self, player, game_map, game_instance):
        """
        Stance-driven combat AI. Melee and ranged share the same
        targeting (_select_target) and movement (_approach/_follow_owner)
        helpers above; they differ only in when they're willing to
        attack and what they do when they can't yet.

        Once dismissed (see dismiss()), this hands off entirely to
        _take_dismissed_turn() instead -- a former companion follows an
        NPCBehavior schedule, not combat orders.

        A downed companion (see take_damage()) hands off to
        _take_downed_turn() instead -- rolling a death save is the only
        thing an unconscious party member does on their turn.

        An Angry companion (see CompanionMood) rolls a small chance
        each turn to turn on the owner instead -- see _attempt_mutiny().
        """
        self.tick_duration(game_instance)
        if not self.alive:
            return

        self._debug_path = None
        if self.heal_cooldown > 0:
            self.heal_cooldown -= 1
        if self.revive_cooldown > 0:
            self.revive_cooldown -= 1

        if self.mood != CompanionMood.NEUTRAL:
            self.mood_recovery_timer += 1
            if self.mood_recovery_timer >= MOOD_RECOVERY_TURNS:
                self.recover_mood(game_instance)

        if self.is_downed:
            self._take_downed_turn(game_instance)
            return

        if self.dismissed:
            self._take_dismissed_turn(game_map, game_instance)
            return

        if self.mood == CompanionMood.ANGRY and self._attempt_mutiny(game_instance):
            return

        if self.stance != CompanionStance.PASSIVE and self._within_leash():
            if self.companion_class.name == "Cleric" and self._take_cleric_support_turn(game_map, game_instance):
                return
            if self.combat_style == "ranged":
                if self._take_ranged_turn(game_map, game_instance):
                    return
            else:
                if self._take_melee_turn(game_map, game_instance):
                    return

        if is_restrained(self):
            # Nothing adjacent to attack (that case already returned
            # above) and speed 0 rules out closing distance or following
            # -- try to break free instead of sitting idle for the rest
            # of the effect's duration.
            self._attempt_escape_restraint(game_instance)
            return

        if self._collect_spent_ammo(game_map, game_instance):
            return

        self._follow_owner(game_map, game_instance)
        # Only chime in on a quiet, non-combat turn (the two branches
        # above already returned early if there was a fight to attack or
        # close distance on) -- ambient flavor, not a battle bark.
        self.speak_ambient(game_instance)

    def _within_leash(self):
        """Whether the companion is still close enough to the owner to
        keep fighting/healing instead of being pulled back -- see
        LEASH_DISTANCE."""
        return _chebyshev_distance(self.x, self.y, self.owner.x, self.owner.y) <= self.LEASH_DISTANCE

    def _attempt_escape_restraint(self, game_instance):
        """
        Spend this turn's action trying to break free of Restrained
        (see core/status_effects.py's Restrained/escape_dc) instead of
        just standing still for the rest of its duration -- speed 0
        already stops _step_toward()/_pathfind_toward() from moving the
        companion anywhere, so an escape attempt is the only useful
        thing left to do on a restrained turn. A successful STR check
        strips the effect immediately, freeing the companion to act
        normally again next turn.
        """
        restraint = next(
            (effect for effect in self.active_status_effects if isinstance(effect, Restrained)), None
        )
        if restraint is None:
            return
        if self.make_saving_throw("STR", restraint.escape_dc, game_instance):
            self.active_status_effects.remove(restraint)
            game_instance.message_log.add_message(f"{self.name} breaks free!", (100, 255, 100))

    def _take_dismissed_turn(self, game_map, game_instance):
        """
        Runs a dismissed companion through the same day/night NPCBehavior
        schedule as any other TownNPC (entities/town_npcs.py): sleeping
        at night, wandering by day, and otherwise keeping to `self.post`
        -- set to wherever it was let go (see _settle_in_world()).

        Reuses TownNPC's own schedule/movement methods (bound onto this
        class just below it -- see the comment there) rather than
        duplicating them. Socializing is left out for simplicity; a
        dismissed companion just keeps its schedule.

        Unlike a plain TownNPC, a dismissed companion doesn't flee an
        aggressive monster -- it's still the same adventurer it was
        recruited as, just no longer under orders (see
        _settle_in_world()'s visual_race/visual_class), so it defends
        itself with the exact same melee/ranged combat AI (_take_melee_
        turn()/_take_ranged_turn()) it used as an active party member,
        overriding the schedule for as long as a fight is on.
        """
        if self.combat_style == "ranged":
            if self._take_ranged_turn(game_map, game_instance):
                return
        elif self._take_melee_turn(game_map, game_instance):
            return

        if is_restrained(self):
            self._attempt_escape_restraint(game_instance)
            return

        hour = self._current_hour(game_instance)
        if hour is None:
            return

        desired = _behavior_for_hour(self.schedule, hour)
        self._reconcile_behavior(desired)

        if self.behavior_state == NPCBehavior.TRAVELING:
            self._advance_along_path(game_map, game_instance, self._travel_target)
            if (self.x, self.y) == self._travel_target:
                self.behavior_state = desired
        elif self.behavior_state == NPCBehavior.WANDERING:
            self._travel_path = None
            self._debug_path = None
            self._wander(game_map, game_instance)
        elif self.behavior_state == NPCBehavior.AT_POST:
            self._advance_along_path(game_map, game_instance, self.post)
        else:
            # SLEEPING: idle at home, nothing to do.
            self._travel_path = None
            self._debug_path = None

    def speak_ambient(self, game_instance):
        """
        Occasionally drops a flavor line into the message log while
        following the player -- lighter-weight than monster.py's
        speak_ambient()/Game.show_monster_ambient_popup() (see that
        method's docstring), since a party member's aside doesn't need
        to interrupt play with a popup the way a spotted monster's line
        does.

        Gated by a cooldown shared across the whole party (see
        Game._companion_ambient_cooldown, ticked down once per player
        turn in next_turn()) rather than one cooldown per companion, so
        recruiting several companions doesn't multiply how often the
        party chatters -- only one line comes through per interval.
        """
        if getattr(game_instance, "_companion_ambient_cooldown", 0) > 0:
            return
        if random.random() > COMPANION_AMBIENT_CHANCE:
            return

        # Draw from this companion's own personality pool, mood-specific
        # if their current mood has one (see CompanionPersonality.
        # ambient_lines_for()), so party members read as distinct people
        # even in how they express grief or anger -- fall back to the
        # generic pool for the defensive case of a personality with no
        # lines of its own (or, in principle, no personality at all).
        if hasattr(self.personality, "ambient_lines_for"):
            pool = self.personality.ambient_lines_for(self.mood)
        else:
            pool = getattr(self.personality, "ambient_lines", None)
        pool = pool or COMPANION_AMBIENT_LINES
        line = random.choice(pool)
        game_instance.message_log.add_message(f'{self.name}: "{line}"', self.color)
        game_instance._companion_ambient_cooldown = COMPANION_AMBIENT_COOLDOWN_TURNS

    def _take_melee_turn(self, game_map, game_instance):
        """Returns True if the companion attacked or moved toward a
        fight this turn (caller should not also follow), False if there
        was nothing to fight and the caller should fall through to
        _follow_owner()."""
        adjacent = self._gather_enemies(game_instance, max_distance=1)
        if adjacent:
            self.attack_enemy(self._select_target(adjacent), game_instance)
            return True

        nearby = self._gather_enemies(game_instance, max_distance=self.DETECTION_RADIUS, require_los=True)
        if nearby:
            target = self._select_target(nearby)
            return self._approach(game_map, game_instance, target.x, target.y)

        return False

    def _take_ranged_turn(self, game_map, game_instance):
        """Priority order: shoot anything already in range+LOS -> kite
        (or scuffle, if out of ammo) away from an adjacent threat ->
        close the distance on a farther enemy -> nothing to do. Returns
        True/False with the same meaning as _take_melee_turn()."""
        in_range = self._gather_enemies(game_instance, max_distance=self.attack_range)
        shootable = [
            enemy for enemy in in_range
            if game_instance.check_line_of_sight(self.x, self.y, enemy.x, enemy.y)
        ]
        if shootable and self._has_ammo():
            self.ranged_attack_enemy(self._select_target(shootable), game_instance)
            return True

        adjacent = self._gather_enemies(game_instance, max_distance=1)
        if adjacent:
            threat = self._select_target(adjacent)
            if self._has_ammo():
                if self._kite_away_from(threat, game_map, game_instance):
                    return True
                # Cornered with nowhere to retreat -- still better than
                # standing still and eating free hits.
                self.melee_scuffle(threat, game_instance)
                return True
            self.melee_scuffle(threat, game_instance)
            return True

        nearby = self._gather_enemies(game_instance, max_distance=self.DETECTION_RADIUS, require_los=True)
        if nearby:
            target = self._select_target(nearby)
            return self._approach(game_map, game_instance, target.x, target.y)

        return False

    # -- lifecycle --------------------------------------------------------

    def dismiss(self, game_instance):
        """
        Player-initiated leave, via the companion menu's Dismiss option
        -- distinct from die(): no death message, no combat implications,
        and unlike the old behavior, the companion doesn't vanish. They
        stay right where they were let go, still alive and visible, just
        no longer following or fighting -- an ordinary bystander again
        (see _leave_party()/_settle_in_world()).
        """
        self.dismissed = True
        game_instance.message_log.add_message(f"{self.name} nods and steps aside.", self.color)
        self._leave_party(game_instance)
        self._settle_in_world(game_instance)

    def die(self, game_instance):
        """Handles the companion falling in battle."""
        add_death_animation = getattr(game_instance, "add_death_animation", None)
        if add_death_animation:
            add_death_animation(self, rotation=270)
        self.alive = False
        bloodstain = Bloodstain(self.x, self.y, game_instance)
        game_instance.bloodstains.append(bloodstain)
        game_instance.message_log.add_message(f"{self.name} has fallen!", (255, 80, 80))
        if self.personality.death_line:
            game_instance.message_log.add_message(
                f'{self.name}: "{self.personality.death_line}"', (255, 80, 80)
            )
        self._leave_party(game_instance)
        self._grieve_party(game_instance)

    def _grieve_party(self, game_instance):
        """Every surviving companion takes this death as one step worse
        mood -- called after _leave_party() so self is already out of
        game_instance.combat_companions and doesn't grieve itself."""
        for companion in game_instance.combat_companions:
            companion.set_mood(CompanionMood.SAD, game_instance)

    def _leave_party(self, game_instance):
        """Shared combat_companions cleanup for both dismiss() and die()
        -- see game.py's self.combat_companions (the CombatCompanion-only
        counterpart to self.companions, which stays reserved for
        EscortCompanion escort deliverables). A dead companion is also
        pulled out of turn_order/entities outright; a dismissed one stays
        in both -- it keeps taking turns, just as an NPCBehavior-driven
        bystander instead of a party member (see _take_dismissed_turn())."""
        if self in getattr(game_instance, 'combat_companions', []):
            game_instance.combat_companions.remove(self)
        if not self.alive:
            if self in game_instance.turn_order:
                game_instance.turn_order.remove(self)
            if self in game_instance.entities:
                game_instance.entities.remove(self)
        game_instance.update_fov()

    def _settle_in_world(self, game_instance):
        """
        Anchors a dismissed companion to wherever it was let go (its new
        `post`/`home`, same fields TownNPC uses) and registers it with
        that overworld chunk, the same way any other persistent NPC
        survives a chunk change (see game.py's chunk["population"]
        handling in generate_overworld_map()) -- without this, the
        companion would still render right now but silently disappear
        the next time the player left and re-entered this chunk, since
        self.entities gets rebuilt from chunk["population"] on every
        chunk load.

        No dungeon equivalent is needed: _snapshot_dungeon_level() already
        keeps anything not in self.combat_companions with the level it
        was left on, and this companion was just removed from that list.
        """
        self.post = (self.x, self.y)
        self.home = (self.x, self.y)
        self.behavior_state = NPCBehavior.WANDERING

        # Restore the visual_race/visual_class markers world/structures.py's
        # _spawn_tavern_patron() originally stashed on this adventurer
        # before recruit_combat_companion() replaced them with a
        # CombatCompanion (see game.py's RACE_CLASS_VISUALS/_try_recruit_
        # patron()) -- a dismissed companion goes back to looking, on
        # paper, like the same tavern-patron adventurer they started as.
        self.visual_race = getattr(self.race, "name", None)
        self.visual_class = self.companion_class.name

        if getattr(game_instance, 'game_state', None) != 'overworld':
            return
        chunk = game_instance.overworld_chunks.get(game_instance.overworld_chunk_coord)
        if chunk is not None:
            chunk.setdefault('population', []).append(self)

    def __repr__(self):
        return (
            f"CombatCompanion({self.name!r}, {self.companion_class.name}, "
            f"personality={self.personality.id}, "
            f"hp={self.hp}/{self.max_hp}, stance={self.stance})"
        )


# Borrowed directly from TownNPC for _take_dismissed_turn() above: these
# methods only ever touch self.x/self.y and duck-typed game/game_map
# state, so binding them onto CombatCompanion lets a dismissed companion
# run the exact same schedule/movement logic as any other TownNPC without
# copying it, and without the inheritance headache of CombatCompanion
# extending both SummonedEntity and TownNPC.
for _method_name in (
    "_current_hour", "_reconcile_behavior", "_advance_along_path", "_wander",
    "_adjacent_walkable", "_can_occupy", "_tile_walkable", "_is_free_of_entities",
):
    setattr(CombatCompanion, _method_name, getattr(TownNPC, _method_name))
