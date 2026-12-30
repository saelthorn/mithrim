from dataclasses import dataclass
from typing import Dict, Tuple


ABILITY_SCORE_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("strength", "STR"),
    ("dexterity", "DEX"),
    ("constitution", "CON"),
    ("intelligence", "INT"),
    ("wisdom", "WIS"),
    ("charisma", "CHA"),
)


@dataclass(frozen=True)
class CharacterBackground:
    id: str
    name: str
    description: str
    quest_title: str
    quest_intro: str
    quest_objective: str
    ability_choices: Tuple[str, str, str]


BACKGROUND_DEFINITIONS: Tuple[CharacterBackground, ...] = (
    CharacterBackground(
        "acolyte", "Acolyte",
        "You served a temple whose oldest prayers were never meant for mortal ears.",
        "The Unanswered Vow",
        "A prayer you learned as a child is answered by a voice from a ruined chapel.",
        "Find the chapel and learn who has been answering your prayers.",
        ("intelligence", "wisdom", "charisma"),
    ),
    CharacterBackground(
        "artisan", "Artisan",
        "You trained in a workshop where a master vanished with an unfinished commission.",
        "The Unfinished Commission",
        "A buyer recognizes the maker's mark on one of your old tools.",
        "Track down the commission and discover why your master disappeared.",
        ("strength", "dexterity", "intelligence"),
    ),
    CharacterBackground(
        "charlatan", "Charlatan",
        "You survived by borrowing names, selling stories, and staying one step ahead.",
        "A Name Owed",
        "A stranger calls you by an identity you buried years ago.",
        "Find the stranger before your old marks do.",
        ("dexterity", "constitution", "charisma"),
    ),
    CharacterBackground(
        "criminal", "Criminal",
        "You once ran jobs for a crew that split after a theft went horribly wrong.",
        "The Last Cut",
        "A stolen token from your old crew turns up in a roadside cache.",
        "Learn who kept the token and what they know about the failed job.",
        ("dexterity", "constitution", "intelligence"),
    ),
    CharacterBackground(
        "entertainer", "Entertainer",
        "You traveled with a troupe whose final performance ended in a fire and a disappearance.",
        "The Empty Stage",
        "A handbill advertises a performance by your vanished troupe.",
        "Follow the handbill's trail and find out who is gathering the old company.",
        ("strength", "dexterity", "charisma"),
    ),
    CharacterBackground(
        "farmer", "Farmer",
        "You left a quiet homestead after strange lights began moving beneath its fields.",
        "What the Furrows Keep",
        "A traveler brings news that your old fields have split open overnight.",
        "Return to the homestead and uncover what disturbed the soil.",
        ("strength", "constitution", "wisdom"),
    ),
    CharacterBackground(
        "guard", "Guard",
        "You kept watch at a border post abandoned after a prisoner vanished from a locked cell.",
        "The Missing Prisoner",
        "A wanted notice bears the seal of the post where you once served.",
        "Find the missing prisoner and learn why your old post was erased from the rolls.",
        ("strength", "intelligence", "wisdom"),
    ),
    CharacterBackground(
        "guide", "Guide",
        "You led travelers through a dangerous pass and lost one party to a path that moved.",
        "The Road That Moves",
        "A mapmaker offers a route drawn in the same impossible hand you remember.",
        "Trace the shifting route and find the travelers who never came back.",
        ("dexterity", "constitution", "wisdom"),
    ),
    CharacterBackground(
        "hermit", "Hermit",
        "You lived alone in the wilds after discovering a truth your neighbors feared.",
        "The Quiet Revelation",
        "A symbol from your years in seclusion appears on a message board in town.",
        "Find who left the symbol and decide whether your revelation should be shared.",
        ("constitution", "wisdom", "charisma"),
    ),
    CharacterBackground(
        "merchant", "Merchant",
        "You crossed the trade roads with a caravan that was lost to a perfectly ordinary fog.",
        "Ledger of the Lost",
        "A surviving page from your caravan ledger appears in a peddler's goods.",
        "Recover the missing ledger and learn what happened to the caravan.",
        ("constitution", "intelligence", "charisma"),
    ),
    CharacterBackground(
        "noble", "Noble",
        "You were raised among rival houses and sent away after a succession dispute.",
        "The Disputed Seal",
        "A sealed letter bearing your family's crest arrives without a sender.",
        "Find the letter's author and uncover who now claims your inheritance.",
        ("strength", "intelligence", "charisma"),
    ),
    CharacterBackground(
        "sage", "Sage",
        "You studied a forbidden history whose final volume was removed from the archive.",
        "The Missing Volume",
        "A note in a familiar cipher points to the volume you were forbidden to read.",
        "Recover the missing history before its keeper destroys it.",
        ("constitution", "intelligence", "wisdom"),
    ),
    CharacterBackground(
        "sailor", "Sailor",
        "You survived a wreck after your ship's compass pointed toward a starless horizon.",
        "A Debt to the Deep",
        "A piece of your wrecked ship washes ashore far inland.",
        "Trace the wreckage's path and learn what called your ship off course.",
        ("strength", "dexterity", "wisdom"),
    ),
    CharacterBackground(
        "scribe", "Scribe",
        "You copied records for a magistrate and found one name being removed from every book.",
        "The Erased Name",
        "A page you copied years ago has been altered in your own handwriting.",
        "Find the missing name and discover who is rewriting the record.",
        ("dexterity", "intelligence", "wisdom"),
    ),
    CharacterBackground(
        "soldier", "Soldier",
        "You left a company after an order sent your unit into a battle that never happened.",
        "Orders from a Dead Captain",
        "A courier delivers a command signed by the captain who died on that march.",
        "Find the source of the order and uncover what happened to your company.",
        ("strength", "dexterity", "constitution"),
    ),
    CharacterBackground(
        "wayfarer", "Wayfarer",
        "You have crossed Mithrim without a home, following rumors of a place you once saw in a dream.",
        "The Place Between Roads",
        "A road sign names a destination that appears in your recurring dream.",
        "Follow the sign and learn why the destination has been waiting for you.",
        ("dexterity", "wisdom", "charisma"),
    ),
)

BACKGROUNDS_BY_ID: Dict[str, CharacterBackground] = {
    background.id: background for background in BACKGROUND_DEFINITIONS
}

COMPANION_DEFAULT_BACKGROUNDS: Dict[str, str] = {
    "Fighter": "soldier",
    "Ranger": "guide",
    "Rogue": "criminal",
    "Wizard": "sage",
    "Cleric": "acolyte",
}
