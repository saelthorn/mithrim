import copy
import json
import random
from pathlib import Path

from core.game import GameState

# ── Currency helpers ─────────────────────────────────────────────────────
# Item prices are stored in copper pieces -- the same base unit
# player.money is tracked in (see player.py) -- so a price can be spent
# down to the copper without ever going fractional. GOLD/SILVER let a
# price be written in whichever denomination reads most naturally for
# that item (a loaf of bread costs a few COPPER, a sturdy sword costs a
# few GOLD) while still storing one plain integer under the hood.
COPPER = 1
SILVER = 10 * COPPER
GOLD = 10 * SILVER


def format_price(copper_amount):
    """
    Render a raw copper amount (the unit every item's `price` -- and
    player.money, see player.py -- is stored in) as a compact coin
    string, e.g. "3g 4s", "5s 2c", "8c". Zero denominations are omitted,
    except a price of exactly 0 which still renders as "0c" so callers
    never end up displaying a blank price. Shared by every screen/shop
    that shows a price (game.py, ui_screens.py, town_npcs.py,
    dungeon_npcs.py) so the format can't drift between them.
    """
    gold, remainder = divmod(copper_amount, GOLD)
    silver, copper = divmod(remainder, SILVER)

    parts = []
    if gold:
        parts.append(f"{gold}g")
    if silver:
        parts.append(f"{silver}s")
    if copper or not parts:
        parts.append(f"{copper}c")
    return " ".join(parts)


class Item:
    """Base class for all items."""
    # Stackable items merge into one inventory slot (up to max_stack) instead
    # of taking a slot each -- see Inventory.add_item(). Non-stackable by
    # default; consumables (Potion/Food/Junk) and stackable ammunition
    # (see the `arrow` item below) turn it on.
    stackable = False
    max_stack = 1

    def __init__(self, name, char, color, description="", price=10 * SILVER,
                 unique=False, unique_id=None):
        self.name = name
        self.char = char
        self.color = color
        self.description = description
        self.price = price
        self.owner = None # The entity that owns this item
        self.x = -1 # Default invalid position
        self.y = -1 # Default invalid position
        self.count = 1 # How many units this stack represents
        # Unique templates can be claimed once per game run. Keep this on
        # Item so quest rewards and future named equipment use the same path.
        self.unique = bool(unique)
        self.unique_id = unique_id

    def __str__(self):
        return self.name

    def can_stack_with(self, other):
        """Whether `other` can merge into this item's stack."""
        return (
            self.stackable and other.stackable
            and type(self) is type(other)
            and self.name == other.name
        )

    def use_one(self):
        """Consume one unit from this stack. Returns True if any remain."""
        self.count = max(0, self.count - 1)
        return self.count > 0

    def on_pickup(self, picker, game_instance):
        """Handle the logic for picking up the item."""
        # Prevent picking up chests or other non-pickupable items
        if isinstance(self, Chest):  # Assuming you have a Chest class
            game_instance.message_log.add_message(f"You cannot pick up the {self.name}. It's too heavy!", (255, 0, 0))
            return False
        
        # Add the item to the picker's inventory
        if picker.inventory.add_item(self):
            self.owner = picker  # Set the owner of the item
            game_instance.message_log.add_message(f"{picker.name} picks up the {self.name}.", (0, 255, 0))
            return True
        else:
            game_instance.message_log.add_message(f"{picker.name}'s inventory is full!", (255, 0, 0))
            return False
        
    def on_drop(self, dropper, game_instance):
        """Called when the item is dropped."""
        if self.name.lower() == "torch":
            self.remaining_torchlight_duration = 0        

        game_instance.message_log.add_message(f"You drop the {self.name}.", self.color)
        dropper.inventory.remove_item(self)
        # Place on map at dropper's position
        self.x = dropper.x
        self.y = dropper.y
        self.dropped_by_player = dropper is getattr(game_instance, "player", None)
        game_instance.game_map.items_on_ground.append(self)
        game_instance.update_fov() # Update FOV to show dropped item


class Potion(Item):
    """A consumable item that provides an effect."""
    stackable = True
    max_stack = 10

    def __init__(self, name, char, color, description, effect_type, effect_value, price):
        super().__init__(name, char, color, description, price)
        self.effect_type = effect_type
        self.effect_value = effect_value

    def use(self, user, game_instance):
        """Apply the potion's effect to the user."""
        if self.effect_type == "heal":
            amount_healed = user.heal(self.effect_value)
            game_instance.message_log.add_message(f"You drink the {self.name} and heal for {amount_healed} HP!", (0, 255, 0))
        # Add other effect types here (e.g., "strength_boost", "poison_cure")

        if not self.use_one():
            user.inventory.remove_item(self) # Stack is empty -- drop the slot
        game_instance.message_log.add_message(f"The {self.name} is consumed.", (150, 150, 150))
        return True


class Food(Item):
    stackable = True
    max_stack = 10

    def __init__(self, name, char, color, description, healing_value, price=0):
        super().__init__(name, char, color, description, price)
        self.healing_value = healing_value # Amount of hunger restored

    def use(self, user, game_instance):
        """This method will be called by Player.use_item, but the actual hunger logic is in Player.eat_food."""
        return True # Indicate that it's a usable item type        



_ATTACK_STYLES_BY_CATEGORY = {
    "longsword": ("Slash", "Stab", "Defensive", "Smash"),
    "shortsword": ("Slash", "Stab"),
    "greatsword": ("Slash", "Stab"),
    "battleaxe": ("Slash", "Smash"),
    "axe": ("Slash", "Smash"),
    "warhammer": ("Smash",),
    "hammer": ("Smash",),
    "mace": ("Smash",),
    "flail": ("Smash",),
    "spear": ("Stab", "Defensive"),
    "polearm": ("Stab", "Defensive"),
    "dagger": ("Slash", "Stab"),
    "rapier": ("Slash", "Stab"),
    "quarterstaff": ("Smash", "Defensive"),
    "shortbow": ("Stab",),
    "crossbow": ("Stab",),
    "bow": ("Stab",),
}


class Weapon(Item):
    """An item that can be equipped for combat."""
    def __init__(self, name, char, color, description, damage_dice, damage_modifier, price, attack_bonus=0, spell_bonus=0, is_two_handed=False, category=None):
        super().__init__(name, char, color, description, price)
        self.damage_dice = damage_dice # e.g., "1d6", "2d4"
        self.damage_modifier = damage_modifier
        self.attack_bonus = attack_bonus # Bonus to hit
        self.spell_bonus = spell_bonus
        self.is_two_handed = is_two_handed
        self.category = category
        self.attack_styles = _ATTACK_STYLES_BY_CATEGORY.get(
            (category or "").lower(), ("Slash",)
        )


class Armor(Item):
    """An item that can be equipped for defense."""
    def __init__(self, name, char, color, description, ac_bonus, price, attack_bonus = 0, spell_bonus=0, category=None):
        super().__init__(name, char, color, description, price)
        self.ac_bonus = ac_bonus # Bonus to AC
        self.attack_bonus = attack_bonus
        self.spell_bonus = spell_bonus
        self.category = category

class OffHand(Item):
    def __init__(self, name, char, color, description, price, ac_bonus=0, attack_bonus=0, spell_bonus=0, damage_dice=None, damage_modifier=0, is_two_handed=False, category=None, remaining_duration=250):
        super().__init__(name, char, color, description, price)
        self.ac_bonus = ac_bonus  # Bonus to armor class if it's a shield
        self.attack_bonus = attack_bonus  # Bonus to attack rolls if it's a weapon
        self.spell_bonus = spell_bonus  # Bonus to spell attacks if it's a magic item
        self.damage_dice = damage_dice  # Damage dice for one-handed weapons (e.g., "1d6")
        self.damage_modifier = damage_modifier  # Additional damage modifier
        self.category = category
        self.is_two_handed = is_two_handed
        self.remaining_duration = remaining_duration # For items like torch that have limited duration when equipped
        self.attack_styles = _ATTACK_STYLES_BY_CATEGORY.get(
            (category or "").lower(), ()
        ) if damage_dice else ()

    def use(self, user, game_instance):
        """Define how the item is used, if applicable."""
        # Implement specific use logic for off-hand items if needed
        pass

class Accessory(Item):
    def __init__(self, name, char, color, description, price, ac_bonus=0, attack_bonus=0, damage_bonus=0, hp_bonus=0, skill_bonus=None, category=None):
        super().__init__(name, char, color, description, price)
        self.ac_bonus = ac_bonus  # Bonus to armor class
        self.attack_bonus = attack_bonus  # Bonus to attack rolls
        self.damage_bonus = damage_bonus  # Bonus to damage
        self.hp_bonus = hp_bonus  # Bonus to max HP
        self.skill_bonus = skill_bonus  # Dict like {"investigation": 2} for skill bonuses
        self.category = category

    def use(self, user, game_instance):
        """Define how the item is used, if applicable."""
        pass

class Helmet(Item):
    """A helmet that can be equipped for defense and stat bonuses."""
    def __init__(self, name, char, color, description, ac_bonus=0, attack_bonus=0, spell_bonus=0, price=10 * SILVER,
                 perception_bonus=0, intelligence_bonus=0, category=None):
        super().__init__(name, char, color, description, price)
        self.ac_bonus = ac_bonus
        self.attack_bonus = attack_bonus
        self.spell_bonus = spell_bonus
        self.perception_bonus = perception_bonus   # bonus to passive perception
        self.intelligence_bonus = intelligence_bonus # flat INT bonus while equipped
        self.category = category


class Boots(Item):
    """Boots that can be equipped for movement and stat bonuses."""
    def __init__(self, name, char, color, description, ac_bonus=0, attack_bonus=0, price=10 * SILVER,
                 speed_bonus=0, stealth_bonus=0, dexterity_bonus=0, spell_bonus=0, category=None):
        super().__init__(name, char, color, description, price)
        self.ac_bonus = ac_bonus
        self.attack_bonus = attack_bonus
        self.spell_bonus = spell_bonus
        self.speed_bonus = speed_bonus     # reserved for future movement speed
        self.stealth_bonus = stealth_bonus   # bonus to stealth checks
        self.dexterity_bonus = dexterity_bonus  # flat DEX bonus while equipped
        self.category = category


class FocusItem(Item):
    """An arcane or divine focus that boosts spell attack rolls and save DCs."""
    def __init__(self, name, char, color, description, spell_bonus=0, price=10 * SILVER,
                 intelligence_bonus=0, wisdom_bonus=0, category=None):
        super().__init__(name, char, color, description, price)
        self.spell_bonus = spell_bonus        # added to spell_bonus stat
        self.intelligence_bonus = intelligence_bonus
        self.wisdom_bonus = wisdom_bonus
        self.category = category


class Tools(Item):
    """An item that can be used in certain situations"""
    def __init__(self, name, char, color, price, description=""):
        super().__init__(name, char, color, description, price)

class Junk(Item):
    """A useless piece of wood."""
    stackable = True
    max_stack = 10

    def __init__(self, name, char, color, description="", price=0):
        super().__init__(name, char, color, description, price)


class Book(Item):
    """A readable item -- using it opens the text in a reading screen
    instead of consuming/equipping it. `text` is the book's full content;
    "\\n\\n" marks a paragraph break. `book_id` identifies it in BOOKS
    (see load_books()) for lookup by content that wants a specific book
    rather than a random one off a loot tier.

    `reward_xp` is granted once, the first time this specific book
    instance is opened -- `xp_awarded` tracks that per-instance (clone_item()
    deep-copies each book off its template, so this never leaks between
    instances of the same book)."""
    def __init__(self, name, char, color, description, text, price=0, book_id=None, reward_xp=0, unique=True):
        super().__init__(name, char, color, description, price, unique=unique, unique_id=book_id)
        self.title = name
        self.text = text
        self.book_id = book_id
        self.reward_xp = reward_xp
        self.xp_awarded = False

    def use(self, user, game_instance):
        game_instance.open_book(self)
        return True


class QuestParchment(Book):
    """Readable quest contract that remains in the player's inventory."""
    def __init__(self, quest_id, title, description):
        super().__init__(
            name="Open Parchment",
            char="op",
            color=(230, 210, 160),
            description=title,
            text=description,
            price=0,
            unique=False,
        )
        self.quest_id = quest_id


class QuestTrophy(Item):
    """A stackable proof item collected for a specific quest."""
    stackable = True
    max_stack = 20

    def __init__(self, quest_id, name, description, char="qt"):
        super().__init__(name, char, (190, 170, 140), description, price=0)
        self.quest_id = quest_id

    def can_stack_with(self, other):
        return (
            super().can_stack_with(other)
            and self.quest_id == getattr(other, "quest_id", None)
        )


# ── Books (content/books/*.json) ─────────────────────────────────────────
# Books live as data, not Python, so writing a new one is just dropping a
# JSON file under BOOKS_CONTENT_ROOT -- organize them into subfolders
# (content/books/lore/, content/books/journals/, ...) however you like;
# the loader recurses and doesn't care where a file sits.
#
# Schema, one book per file:
#   {
#     "id": "tattered_journal",       # required, unique -- see get_book()
#     "name": "Tattered Journal",
#     "char": "bk",
#     "color": [150, 120, 80],
#     "description": "...",
#     "price": 20,                     # copper, optional (default 0)
#     "paragraphs": ["...", "..."],    # joined with a blank line between
#     "loot_tiers": ["tier_1"],        # optional -- auto-add to loot tier(s)
#     "reward_xp": 10                  # optional -- granted once, on first read
#   }
# "text" (a single string, "\n\n" for paragraph breaks) works in place of
# "paragraphs" too, whichever reads more naturally for a given book.
BOOKS_CONTENT_ROOT = "content/books"
BOOKS = {}           # book_id -> Book template
BOOK_LOAD_ERRORS = []  # "source: message" strings, flushed to the message log by game.py at startup
_CLAIMED_UNIQUE_ITEM_IDS = set()


def reset_unique_items():
    """Start a fresh per-run ledger of unique items that have spawned."""
    _CLAIMED_UNIQUE_ITEM_IDS.clear()


def claim_unique_item(template):
    """Clone a unique template once per run, or return None if already claimed.

    This is the common spawn path for random loot, fixed book placements, and
    future quest or equipment rewards. A claim is spent when the item spawns,
    even if the player later leaves it behind.
    """
    if not template.unique:
        return clone_item(template)
    unique_id = template.unique_id
    if not unique_id or unique_id in _CLAIMED_UNIQUE_ITEM_IDS:
        return None
    _CLAIMED_UNIQUE_ITEM_IDS.add(unique_id)
    return clone_item(template)


def _book_from_dict(data, source):
    book_id = data.get("id")
    if not book_id:
        raise ValueError("missing required field 'id'")
    text = data["text"] if "text" in data else "\n\n".join(data.get("paragraphs", []))
    return Book(
        name=data["name"],
        char=data.get("char", "bk"),
        color=tuple(data.get("color", (150, 130, 90))),
        description=data.get("description", ""),
        text=text,
        price=data.get("price", 0),
        book_id=book_id,
        reward_xp=data.get("reward_xp", 0),
        unique=data.get("unique", True),
    )


def load_books(root=BOOKS_CONTENT_ROOT):
    """Load every *.json file under `root` into BOOKS, keyed by id.
    Recurses into subfolders. Malformed files are skipped, with the
    problem recorded in BOOK_LOAD_ERRORS rather than crashing.

    Returns a dict of loot_tier name -> list of Book templates, for the
    Loot Tables section below to fold into _LOOT_TIER_1/2/3.
    """
    books_by_tier = {}
    path_root = Path(root)
    for path in sorted(path_root.rglob("*.json")):
        source = str(path.relative_to(path_root))
        try:
            data = json.loads(path.read_text())
            book = _book_from_dict(data, source)
        except (OSError, json.JSONDecodeError, KeyError, ValueError) as exc:
            BOOK_LOAD_ERRORS.append(f"{source}: {exc}")
            continue

        if book.book_id in BOOKS:
            BOOK_LOAD_ERRORS.append(f"{source}: duplicate book id {book.book_id!r}")
            continue

        BOOKS[book.book_id] = book
        for tier in data.get("loot_tiers", []):
            books_by_tier.setdefault(tier, []).append(book)
    return books_by_tier


def get_book(book_id):
    """Look up a loaded book template by id -- for placing a specific
    book in a chest/reward rather than a random one off a loot tier.
    Returns None if no book with that id was loaded."""
    return BOOKS.get(book_id)


_BOOKS_BY_TIER = load_books()


# --- NEW CHEST CLASS ---
class Chest(Item):
    def __init__(self, x, y, contents=None):
        super().__init__("Chest", 'C', (139, 69, 19), "A sturdy wooden chest.")
        self.x = x
        self.y = y
        self.opened = False
        self.contents = contents if contents is not None else [] # List of Item objects
   
    def open(self, opener, game_instance):
        """Opens the chest and transfers its contents to the opener's inventory."""
        if self.opened:
            game_instance.message_log.add_message("This chest is already empty.", (150, 150, 150))
            return
        game_instance.message_log.add_message("You open the chest...", (255, 215, 0))
        self.opened = True
        self.char = 'O' # <--- CHANGE THIS LINE to the new character for open chest
        if hasattr(game_instance, "show_loot_storage"):
            game_instance.show_loot_storage("Chest storage", self.contents, self)
        return
        if not self.contents:
            game_instance.message_log.add_message("It's empty!", (150, 150, 150))
            return
        items_given = []
        for item in list(self.contents): # Iterate over a copy as we modify the list
            if opener.inventory.add_item(item):
                items_given.append(item.name)
                self.contents.remove(item) # Remove from chest's contents
            else:
                game_instance.message_log.add_message(f"Your inventory is full! You couldn't pick up the {item.name}.", (255, 0, 0))
                # Leave item in chest if inventory is full
        if items_given:
            game_instance.message_log.add_message(f"You found: {', '.join(items_given)}!", (0, 255, 0))
        else:
            game_instance.message_log.add_message("Your inventory is full, you couldn't take anything.", (255, 0, 0))

    def on_pickup(self, picker, game_instance):
        """Handle the logic for picking up the chest."""
        game_instance.message_log.add_message(f"You cannot pick up the {self.name}. It's too heavy!", (255, 0, 0))
        return False  # Prevent pickup            

class IndoorChest(Item):
    def __init__(self, x, y, contents=None):
        super().__init__("Chest", 'IC', (139, 69, 19), "A sturdy wooden chest.")
        self.x = x
        self.y = y
        self.opened = False
        self.contents = contents if contents is not None else [] # List of Item objects
   
    def open(self, opener, game_instance):
        """Opens the chest and transfers its contents to the opener's inventory."""
        if self.opened:
            game_instance.message_log.add_message("This chest is already empty.", (150, 150, 150))
            return
        game_instance.message_log.add_message("You open the chest...", (255, 215, 0))
        self.opened = True
        self.char = 'ICO' # <--- CHANGE THIS LINE to the new character for open chest
        if hasattr(game_instance, "show_loot_storage"):
            game_instance.show_loot_storage("Chest storage", self.contents, self)
        return
        if not self.contents:
            game_instance.message_log.add_message("It's empty!", (150, 150, 150))
            return
        items_given = []
        for item in list(self.contents): # Iterate over a copy as we modify the list
            if opener.inventory.add_item(item):
                items_given.append(item.name)
                self.contents.remove(item) # Remove from chest's contents
            else:
                game_instance.message_log.add_message(f"Your inventory is full! You couldn't pick up the {item.name}.", (255, 0, 0))
                # Leave item in chest if inventory is full
        if items_given:
            game_instance.message_log.add_message(f"You found: {', '.join(items_given)}!", (0, 255, 0))
        else:
            game_instance.message_log.add_message("Your inventory is full, you couldn't take anything.", (255, 0, 0))

    def on_pickup(self, picker, game_instance):
        """Handle the logic for picking up the chest."""
        game_instance.message_log.add_message(f"You cannot pick up the {self.name}. It's too heavy!", (255, 0, 0))
        return False  # Prevent pickup        

class OutdoorChest(Item):
    def __init__(self, x, y, contents=None):
        super().__init__("Chest", 'OC', (139, 69, 19), "A sturdy wooden chest.")
        self.x = x
        self.y = y
        self.opened = False
        self.contents = contents if contents is not None else [] # List of Item objects
   
    def open(self, opener, game_instance):
        """Opens the chest and transfers its contents to the opener's inventory."""
        if self.opened:
            game_instance.message_log.add_message("This chest is already empty.", (150, 150, 150))
            return
        game_instance.message_log.add_message("You open the chest...", (255, 215, 0))
        self.opened = True
        self.char = 'OCO' # <--- CHANGE THIS LINE to the new character for open chest
        if hasattr(game_instance, "show_loot_storage"):
            game_instance.show_loot_storage("Chest storage", self.contents, self)
        return
        if not self.contents:
            game_instance.message_log.add_message("It's empty!", (150, 150, 150))
            return
        items_given = []
        for item in list(self.contents): # Iterate over a copy as we modify the list
            if opener.inventory.add_item(item):
                items_given.append(item.name)
                self.contents.remove(item) # Remove from chest's contents
            else:
                game_instance.message_log.add_message(f"Your inventory is full! You couldn't pick up the {item.name}.", (255, 0, 0))
                # Leave item in chest if inventory is full
        if items_given:
            game_instance.message_log.add_message(f"You found: {', '.join(items_given)}!", (0, 255, 0))
        else:
            game_instance.message_log.add_message("Your inventory is full, you couldn't take anything.", (255, 0, 0))

    def on_pickup(self, picker, game_instance):
        """Handle the logic for picking up the chest."""
        game_instance.message_log.add_message(f"You cannot pick up the {self.name}. It's too heavy!", (255, 0, 0))
        return False  # Prevent pickup        

class LockedChest(Chest):
    """A chest secured with an iron lock. Requires Thieves' Tools and a Dexterity check to open."""
    LOCK_DC = 12

    def __init__(self, x, y, contents=None):
        super().__init__(x, y, contents)
        self.name = "Locked Chest"
        self.char = 'C'
        self.color = (100, 110, 130)  # Steel-gray, distinct from the warm-brown regular chest
        self.description = "A sturdy chest secured with an iron lock."
        self.is_locked = True

    def open(self, opener, game_instance):
        if self.opened:
            game_instance.message_log.add_message("This chest is already empty.", (150, 150, 150))
            return

        if self.is_locked:
            # Check for Thieves' Tools in the opener's inventory
            tools = next(
                (item for item in opener.inventory.items
                 if isinstance(item, Tools) and item.name == "Thieves' Tools"),
                None
            )
            if tools is None:
                game_instance.message_log.add_message(
                    "The chest is locked. You need Thieves' Tools to pick the lock.",
                    (200, 150, 50)
                )
                return

            # Dexterity (Thieves' Tools) check vs DC 12
            roll = random.randint(1, 20)
            dex_mod = opener.get_ability_modifier(opener.dexterity)
            total = roll + dex_mod

            if total >= self.LOCK_DC:
                game_instance.message_log.add_message(
                    f"You pick the lock! (rolled {roll}{dex_mod:+d} = {total} vs DC {self.LOCK_DC})",
                    (255, 215, 0)
                )
                self.is_locked = False
            else:
                game_instance.message_log.add_message(
                    f"You fail to pick the lock. (rolled {roll}{dex_mod:+d} = {total} vs DC {self.LOCK_DC})",
                    (200, 80, 80)
                )
                return

        # Lock cleared — open normally
        game_instance.message_log.add_message("You open the chest...", (255, 215, 0))
        self.opened = True
        self.char = 'olc'
        if hasattr(game_instance, "show_loot_storage"):
            game_instance.show_loot_storage("Chest storage", self.contents, self)
        return

        if not self.contents:
            game_instance.message_log.add_message("It's empty!", (150, 150, 150))
            return

        items_given = []
        for item in list(self.contents):
            if opener.inventory.add_item(item):
                items_given.append(item.name)
                self.contents.remove(item)
            else:
                game_instance.message_log.add_message(
                    f"Your inventory is full! You couldn't pick up the {item.name}.", (255, 0, 0)
                )
        if items_given:
            game_instance.message_log.add_message(f"You found: {', '.join(items_given)}!", (0, 255, 0))
        else:
            game_instance.message_log.add_message("Your inventory is full, you couldn't take anything.", (255, 0, 0))


class CampfireKit(Item):
    def __init__(self):
        super().__init__(name="Campfire Kit", char="cf", color=(255, 140, 0), description="A kit to set up a campfire.", price=25 * SILVER)
        self.uses_left = 5  # Number of uses for the campfire kit

    def use(self, user, game_instance):
        """Use the campfire kit to drop it at the player's position and emit light."""
        if self.uses_left > 0:
            
            if game_instance.game_state in [GameState.INVENTORY, GameState.INVENTORY_MENU, GameState.DUNGEON]:
                game_instance.message_log.add_message("Closing inventory to drop the campfire kit.", (150, 150, 150))
                game_instance.selected_inventory_item = None  # Reset selected item

            self.x = user.x  # Set the x position to the player's x
            self.y = user.y  # Set the y position to the player's y
            game_instance.game_map.items_on_ground.append(self)  

            game_instance.message_log.add_message(f"{user.name} sets down a campfire kit!", (0, 255, 0))
            self.uses_left -= 1  # Decrease the number of uses left
            game_instance.player.inventory.remove_item(self)  
            
            if self.uses_left <= 0:
                game_instance.message_log.add_message(f"The Campfire Kit has broken and is no longer usable.", (255, 0, 0))
                user.inventory.remove_item(self)  
            
            return True
        else:
            game_instance.message_log.add_message("The Campfire Kit has no uses left.", (255, 0, 0))
            return False

            


# --- Junk Items ---
wood_plank = Junk(
    name="Plank",
    char="pn",
    color=(139, 69, 19),
    description="Just a useless piece of wood.",
    price = 1 * SILVER
)


# --- Pre-defined Items (Examples) ---
lesser_healing_potion = Potion(
    name="Lesser Healing Potion",
    char="!",
    color=(255, 80, 80),
    description="Restores a small amount of health.",
    effect_type="heal",
    effect_value=10, # Heals 8 HP
    price = 10 * SILVER
)

greater_healing_potion = Potion(
    name="Greater Healing Potion",
    char="!",
    color=(240, 0, 0),
    description="Restores a great amount of health.",
    effect_type="heal",
    effect_value=24,
    price = 20 * SILVER
)



meat = Food(
    name="Meat",
    description="A meat from unknown origin, chewy but full of taste.",
    healing_value=40,
    price=15 * SILVER,
    char="met",
    color=(255, 0, 0)
)

carrot = Food(
    name="Carrot",
    description="A crunchy vegetable that has a sweet and earthy flavor.",
    healing_value=15,
    price=5 * SILVER,
    char="crt",
    color=(143, 188, 143)
)

green_apple = Food(
    name="Green Apple",
    description="A fruit that has sweet and tarty taste.",
    healing_value=15,
    price=5 * SILVER,
    char="gra",
    color=(0, 255, 0)
)

fromage = Food(
    name="Fromage",
    description="Ce type de fromage est un peu salé et a une saveur umami.",
    healing_value=30,
    price=12 * SILVER,
    char="frg",
    color=(255, 255, 0)
)

bread = Food(
    name="Bread",
    description="Food that is often brought when crawling dungeons.",
    healing_value=25,
    price=8 * SILVER,
    char="brd",
    color=(200, 200, 100)
)

mushroom = Food(
    name="Mushroom",
    description="Food that is often found in dungeon, has a distinct earthy flavour.",
    healing_value=10,
    price=0,
    char="msm",
    color=(220, 220, 220)
)


WEAPON_CATEGORIES = {
    "Ammunition": ["Arrow"],
    "Bow": ["Long Bow", "Short Bow", "Cross Bow", "Hand Crossbow"],
    "Dagger": ["Iron Dagger", "Silver Dagger"],
    "Orb": ["Glass Orb", "Orb of Chaos"],
    "Shortsword": ["Iron Short Sword", "Bronze Short Sword", "Flameheart Short Sword"],
    "Longsword": ["Steel Long Sword", "Iron Long Sword", "Adamantine Long Sword"],
    "Quarterstaff": ["Oak Staff", "Apprentice's Staff", "Staff of the Magi", "Sturdy Quarterstaff"],
    "Battleaxe": ["Steel Battle Axe", "Dwarven Battle Axe"],
    "Polearm": ["Iron Polearm"],
    "Rapier": ["Steel Rapier", "Duelists Rapier"],
    "Hammer": ["Iron Hammer", "Dragonsbane Warhammer", "Steel Maul"],
    "Mace": ["Steel Mace"],
    "Flail": ["Dwarven Flail", "Flameheart Flail"],
    "Torch": ["Torch"]
}

torch = OffHand(
    name="Torch", 
    char='th', 
    color=(255, 140, 0), 
    description="A burning torch that can be held in your off-hand. Provides extra light.", 
    damage_modifier=1,
    attack_bonus=0,
    price=10 * SILVER,
    remaining_duration=350
)
# Torches share an inventory slot, like other stackable consumables.
torch.stackable = True
torch.max_stack = 10

throwing_knife = OffHand(
    name="Throwing Knife",
    char="thr", # Using same char as other weapons for now
    color=(180, 180, 180),
    description="A small knife designed for throwing.",
    damage_dice="1d4",
    damage_modifier=1,
    attack_bonus=2,
    price = 10 * SILVER,
    category="Dagger"
)
# Torches share an inventory slot, like other stackable consumables.
throwing_knife.stackable = True
throwing_knife.max_stack = 5

spell_book = FocusItem(
    name="Spell Book",
    char="spb",
    color=(120, 0, 220),
    description="A wizard's spell book that enables advanced spellcasting.",
    spell_bonus=4,
    #intelligence_bonus=2,

    price=50 * SILVER,
    category="Spellbook"
)

holy_symbol = FocusItem(
    name="Holy Symbol",
    char="hsy",
    color=(255, 255, 0),
    description="A sacred symbol of great power.",
    spell_bonus=4,
    #wisdom_bonus=2,

    price=40 * SILVER,
    category="Holy Symbol",
)

iron_dagger = OffHand(
    name="Iron Dagger",
    char="dgr", # Using same char as other weapons for now
    color=(180, 180, 180),
    description="A small, light blade.",
    damage_dice="1d4",
    damage_modifier=2,
    attack_bonus=1,
    price = 15 * SILVER,
    category="Dagger"
)

silver_dagger = OffHand(
    name="Silver Dagger",
    char="sdr", # Using same char as other weapons for now
    color=(180, 180, 180),
    description="A silver blade.",
    damage_dice="1d4",
    damage_modifier=3,
    attack_bonus=3,
    price = 30 * SILVER,
    category="Dagger"
)

glass_orb = OffHand(
    name="Glass Orb",
    char="glo",
    color=(200, 200, 200),
    description="A glass orb.",
    damage_dice="1d4",
    spell_bonus=1,
    attack_bonus=1,
    price=20 * SILVER,
    category="Orb"
)

orb_of_chaos = OffHand(
    name="Orb of Chaos",
    char="ooc",
    color=(200, 200, 200),
    description="An orb that brings chaos.",
    damage_dice="1d4",
    spell_bonus=3,
    attack_bonus=4,
    price=40 * SILVER,
    category="Orb"
)

arrow = OffHand(
    name="Arrow",
    char="arr",
    color=(180, 180, 180),
    description="Ammunition for bows.",
    damage_dice="1d4",
    damage_modifier=0,
    attack_bonus=0,
    price = 1 * SILVER,
    category="Ammunition"
)
# Ammunition stacks like any other consumable, unlike other OffHand items.
arrow.stackable = True
arrow.max_stack = 10

long_bow = Weapon(
    name="Long Bow",
    char="lbo",
    color=(150, 150, 150),
    description="A long bow for ranged attacks.",
    damage_dice="1d8",
    damage_modifier=1,
    attack_bonus=2,
    price = 30 * SILVER,
    category="Bow"
)

short_bow = Weapon(
    name="Short Bow",
    char="sbo",
    color=(150, 150, 150),
    description="A short bow for ranged attacks.",
    damage_dice="1d6",
    damage_modifier=1,
    attack_bonus=1,
    price = 20 * SILVER,
    category="Bow"
)

crossbow = Weapon(
    name="Cross Bow",
    char="crb",
    color=(150, 150, 150),
    description="A cross bow for ranged attacks",
    damage_dice="1d8",
    damage_modifier=2,
    attack_bonus=1,
    price= 30 * SILVER,
    category="Bow"
)

hand_crossbow = OffHand(
    name="Hand Crossbow",
    char="hbo",
    color=(150, 150, 150),
    description="A crossbow for ranged attacks.",
    damage_dice="1d6",
    damage_modifier=0,
    attack_bonus=1,
    price = 15 * SILVER,
    category="Bow"
)

iron_short_sword = Weapon(
    name="Iron Short Sword",
    char="shs",
    color=(150, 150, 150),
    description="A basic short sword.",
    damage_dice="1d6",
    damage_modifier=0,
    attack_bonus=0,
    price = 10 * SILVER,
    category="Shortsword"
)

flameheart_short_sword = Weapon(
    name="Flameheart Short Sword",
    char="fhs",
    color=(150, 150, 150),
    description="A short sword infused in fire magic.",
    damage_dice="1d6",
    damage_modifier=2,
    attack_bonus=2,
    price = 30 * SILVER,
    category="Shortsword"
)

bronze_short_sword = Weapon(
    name="Bronze Short Sword",
    char="bss",
    color=(150, 150, 150),
    description="An old bronze shortsword.",
    damage_dice="1d6",
    damage_modifier=0,
    attack_bonus=0,
    price = 5 * SILVER,
    category="Shortsword"
)


iron_long_sword = Weapon(
    name="Iron Long Sword",
    char="lns",
    color=(150, 150, 150),
    description="A adventurer's sword.",
    damage_dice="1d8",
    damage_modifier=0,
    attack_bonus=1,
    price = 15 * SILVER,
    category="Longsword"
)

steel_long_sword = Weapon(
    name="Steel Long Sword",
    char="sls",
    color=(150, 150, 150),
    description="A steel longsword.",
    damage_dice="1d8",
    damage_modifier=1,
    attack_bonus=2,
    price = 25 * SILVER,
    category="Longsword"
)

adamantine_long_sword = Weapon(
    name="Adamantine Long Sword",
    char="als",
    color=(150, 150, 150),
    description="A adamantine long sword.",
    damage_dice="1d8",
    damage_modifier=4,
    attack_bonus=2,
    price = 50 * SILVER,
    category="Longsword"
)


steel_battle_axe = Weapon(
    name="Steel Battle Axe",
    char="sba",
    color=(150, 150, 150),
    description="Steel battle axe.",
    damage_dice="1d12",
    damage_modifier=1,
    attack_bonus=0,
    price = 15 * SILVER,
    category="Battleaxe"
)

dwarven_battle_axe = Weapon(
    name="Dwarven Battle Axe",
    char="dba",
    color=(150, 150, 150),
    description="A dwarven battle tested axe.",
    damage_dice="1d12",
    damage_modifier=1,
    attack_bonus=3,
    price = 30 * SILVER,
    is_two_handed=True,
    category="Battleaxe"
)

iron_polearm = Weapon(
    name="Iron Polearm",
    char="pla",
    color=(150, 150, 150),
    description="A battle tested axe.",
    damage_dice="1d10",
    damage_modifier=1,
    attack_bonus=2,
    price = 25 * SILVER,
    is_two_handed=True,
    category="Polearm"
)

oak_staff = Weapon(
    name="Oak Staff",
    char="oas",
    color=(150, 150, 150),
    description="A sturdy wooden staff, doubles as arcane focus.",
    damage_dice="1d6",
    damage_modifier=0,
    attack_bonus=1,
    spell_bonus=1,
    price = 20 * SILVER,
    category="Quarterstaff"
)

apprentices_staff = Weapon(
    name="Apprentice's Staff",
    char="aps",
    color=(150, 150, 150),
    description="A sturdy wooden staff, doubles as arcane focus.",
    damage_dice="1d6",
    damage_modifier=2,
    attack_bonus=1,
    spell_bonus=2,
    price = 30 * SILVER,
    category="Quarterstaff"
)

staff_of_magi = Weapon(
    name="Staff of the Magi",
    char="som",
    color=(10, 10, 220),
    description="A staff of the magi.",
    damage_dice="1d6",
    damage_modifier=4,
    attack_bonus=1,
    spell_bonus=3,
    price = 50 * SILVER,
    category="Quarterstaff"
)

sturdy_quarterstaff = Weapon(
    name="Sturdy Quarterstaff",
    char="qst",
    color=(139, 69, 19),
    description="A sturdy wooden staff.",
    damage_dice="1d6",
    damage_modifier=2,
    attack_bonus=3,
    spell_bonus=0,
    price = 20 * SILVER,
    category="Quarterstaff"
)

steel_rapier = Weapon(
    name="Steel Rapier",
    char="srp",
    color=(175, 175, 175),
    description="Steel rapier.",
    damage_dice="1d8",
    damage_modifier=1,
    attack_bonus=0,
    price=20 * SILVER,
    category="Rapier"
)

duelists_rapier = Weapon(
    name="Duelists Rapier",
    char="dlr",
    color=(175, 175, 175),
    description="A duelists rapier.",
    damage_dice="2d8",
    damage_modifier=2,
    attack_bonus=1,
    price=60 * SILVER,
    category="Rapier"
)

iron_hammer = OffHand(
    name="Iron Hammer",
    char="irh",
    color=(175, 175, 175),
    description="A iron hammer.",
    damage_dice="1d8",
    damage_modifier=1,
    attack_bonus=0,
    price=15 * SILVER,
    category="Hammer"
)

dragonsbane_warhammer = Weapon(
    name="Dragonsbane Warhammer",
    char="dbw",
    color=(175, 175, 175),
    description="A warhammer that has seen the end of countless dragons.",
    damage_dice="2d8",
    damage_modifier=4,
    attack_bonus=3,
    price=70 * SILVER,
    is_two_handed=True,
    category="Hammer"
)

steel_maul = Weapon(
    name="Steel Maul",
    char="mul",
    color=(175, 175, 175),
    description="A steel maul.",
    damage_dice="2d6",
    damage_modifier=2,
    attack_bonus=1,
    price=30 * SILVER,
    is_two_handed=True,
    category="Hammer"
)

steel_mace = Weapon(
    name="Steel Mace",
    char="stm",
    color=(200, 200, 200),
    description="A steel mace.",
    damage_dice="1d6",
    damage_modifier=1,
    attack_bonus=1,
    price=25 * SILVER,
    category="Mace"
)

dwarven_flail = Weapon(
    name="Dwarven Flail",
    char="dwf",
    color=(200, 200, 200),
    description="A dwarven flail.",
    damage_dice="1d8",
    damage_modifier=2,
    attack_bonus=1,
    price=35 * SILVER,
    category="Flail"
)

flameheart_flail = Weapon(
    name="Flameheart Flail",
    char="fhf",
    color=(200, 200, 200),
    description="A flameheart flail.",
    damage_dice="1d8",
    damage_modifier=4,
    attack_bonus=2,
    price=50 * SILVER,
    category="Flail"
)





ARMOR_CATEGORIES = {
    "Light": ["Padded Armor", "Studded Leather Armor", "Robes", "Robes of Protection", "Leather Cap", "Mage's Circlet", "Hood of Shadows", "Leather Boots", "Boots of Stealth", "Boots of Speed"],
    "Medium": ["Chainmail Armor", "Half Plate Armor", "Scale Mail Armor", "Iron Helmet", "Steel Helmet", "Iron Greaves"],
    "Heavy": ["Full Plate Armor", "Great Helm", "Dwarven Stompers"],

    "Shield": ["Round Shield", "Kite Shield", "Tower Shield"]
}

round_shield = OffHand(
    name="Round Shield",
    char="rsh",
    color=(175, 175, 175),
    description="A round shield.",
    ac_bonus=1,
    price=15 * SILVER,
    category="Shield"

)

kite_shield = OffHand(
    name="Kite Shield",
    char="ksh",
    color=(175, 175, 175),
    description="A kite shield.",
    ac_bonus=2, 
    attack_bonus=-1, # Heavier shield that provides more AC but imposes a penalty to attack rolls
    price=35 * SILVER,
    category="Shield"
)

tower_shield = OffHand(
    name="Tower Shield",
    char="tsh",
    color=(175, 175, 175),
    description="A tower shield.",
    ac_bonus=3, 
    attack_bonus=-2, # Heavier shield that provides more AC but imposes a penalty to attack rolls
    price=50 * SILVER,
    category="Shield"
)

padded_armor = Armor(
    name="Padded Armor",
    char="pda",
    color=(139, 69, 19),
    description="Light leather armor.",
    ac_bonus=1, # Adds 1 to base AC
    price = 10 * SILVER,
    category="Light"
)

studded_leather_armor = Armor(
    name="Studded Leather Armor",
    char="sla",
    color=(139, 69, 19),
    description="A studded leather armor.",
    ac_bonus=2,
    attack_bonus=1,
    price=20 * SILVER,
    category="Light"
)

chainmail_armor = Armor(
    name="Chainmail Armor",
    char="cha",
    color=(175, 175, 175),
    description="Chainmail armor.",
    ac_bonus=2, # Adds 1 to base AC
    price = 20 * SILVER,
    category="Medium"
)

half_plate_armor = Armor(
    name="Half Plate Armor",
    char="hpa",
    color=(175, 175, 175),
    description="A half plate armor.",
    ac_bonus=3,
    attack_bonus=-1, 
    price=30 * SILVER,
    category="Medium"
)

scale_mail_armor = Armor(
    name="Scale Mail Armor",
    char="sma",
    color=(175, 175, 175),
    description="A scale mail armor.",
    ac_bonus=2,
    price=25 * SILVER,
    category="Medium"
)

full_plate_armor = Armor(
    name="Full Plate Armor",
    char="fpa",
    color=(175, 175, 175),
    description=("Full plate armor."),
    ac_bonus=4,
    attack_bonus=-2, 
    price=50 * SILVER,
    category="Heavy"
)

robes = Armor(
    name="Robes",
    char="rbs", # Using same char as other armor for now
    color=(100, 100, 200),
    description="Simple cloth robes.",
    ac_bonus=0, # Robes typically provide no AC bonus, relying on Dex
    price = 10 * SILVER,
    category="Light"
)

robes_of_protection = Armor(
    name="Robes of Protection",
    char="rop",
    color=(150, 20, 20),
    description="A robe infused with protection magic.",
    ac_bonus=4,
    price=40 * SILVER,
    category="Light"
)

# ── Helmets ──────────────────────────────────────────────────────────────────
leather_cap = Helmet(
    name="Leather Cap",
    char="lc",
    color=(139, 100, 60),
    description="A simple leather cap. Provides minimal protection.",
    ac_bonus=0,
    #perception_bonus=1,
    price=10 * SILVER,
    category="Light"
)

iron_helmet = Helmet(
    name="Iron Helmet",
    char="ih",
    color=(160, 160, 160),
    description="A solid iron helmet. Protects the head from blows.",
    ac_bonus=1,
    price=15 * SILVER,
    category="Medium"
)

steel_helmet = Helmet(
    name="Steel Helmet",
    char="sh",
    color=(180, 180, 190),
    description="A well-crafted steel helmet.",
    ac_bonus=2,
    price=20 * SILVER,
    category="Medium"
)

great_helm = Helmet(
    name="Great Helm",
    char="gh",
    color=(200, 200, 210),
    description="A full great helm. Heavy but excellent protection.",
    ac_bonus=3,
    attack_bonus=-1, 
    price=30 * SILVER,
    category="Heavy"
)

mages_circlet = Helmet(
    name="Mage's Circlet",
    char="mc",
    color=(120, 80, 200),
    description="An enchanted circlet that sharpens the mind.",
    ac_bonus=0,
    attack_bonus=0,
    spell_bonus=2,
    price=40 * SILVER,
    category="Light"
)

hood_of_shadows = Helmet(
    name="Hood of Shadows",
    char="hs",
    color=(50, 50, 70),
    description="A dark hood that aids in concealment.",
    ac_bonus=2,
    attack_bonus=1,
    #perception_bonus=2,
    price=45 * SILVER,
    category="Light"
)

# ── Boots ─────────────────────────────────────────────────────────────────────
leather_boots = Boots(
    name="Leather Boots",
    char="lb",
    color=(139, 100, 60),
    description="Simple leather boots. Light and comfortable.",
    ac_bonus=0,
    price=10 * SILVER,
    category="Light"
)

iron_greaves = Boots(
    name="Iron Greaves",
    char="ig",
    color=(160, 160, 160),
    description="Iron leg guards. Heavy but protective.",
    ac_bonus=1,
    price=20 * SILVER,
    category="Medium"
)

boots_of_speed = Boots(
    name="Boots of Speed",
    char="bs",
    color=(80, 180, 220),
    description="Enchanted boots that make your steps lighter and quicker.",
    ac_bonus=1,
    attack_bonus=2, 
    #speed_bonus=1,
    #dexterity_bonus=1,
    price=40 * SILVER,
    category="Light"
)

boots_of_stealth = Boots(
    name="Boots of Stealth",
    char="bst",
    color=(40, 40, 55),
    description="Soft-soled boots that muffle your footsteps.",
    ac_bonus=0,
    #stealth_bonus=3,
    attack_bonus=1,
    price=40 * SILVER,
    category="Light"
)

dwarven_stompers = Boots(
    name="Dwarven Stompers",
    char="ds",
    color=(120, 80, 40),
    description="Thick dwarven-forged boots. Built to last forever.",
    ac_bonus=2,
    attack_bonus=-2, 
    price=40 * SILVER,
    category="Heavy"
)

# ── Focus Items ───────────────────────────────────────────────────────────────

thieves_tools = Tools(
    name="Thieves' Tools",
    char="tt",
    color=(255, 215, 0),
    description="Tools to unlock/disable trinkets",
    price = 10 * SILVER
)


# ── Loot Tables ───────────────────────────────────────────────────────────────

# Tier 1: Common gear found in early floors (levels 1-3)
_LOOT_TIER_1 = [
    lesser_healing_potion, lesser_healing_potion,  # weighted up — potions are common
    torch, torch,
    mushroom, carrot, green_apple, bread,
    wood_plank,
    iron_dagger, bronze_short_sword, iron_short_sword,
    oak_staff, iron_hammer,
    padded_armor, robes, leather_cap, leather_boots,
    round_shield,
    throwing_knife, thieves_tools,
]

# Tier 2: Uncommon gear found in mid floors (levels 3-5)
_LOOT_TIER_2 = [
    lesser_healing_potion, greater_healing_potion,
    fromage, meat, bread,
    silver_dagger, iron_long_sword, steel_long_sword,
    steel_rapier, steel_battle_axe, iron_polearm,
    steel_mace, dwarven_flail, glass_orb,
    studded_leather_armor, chainmail_armor, scale_mail_armor,
    kite_shield, round_shield,
    iron_helmet, steel_helmet, iron_greaves,
    boots_of_stealth,
    spell_book, holy_symbol,
]

# Tier 3: Rare gear found in deep floors (levels 5+)
_LOOT_TIER_3 = [
    greater_healing_potion, greater_healing_potion,
    flameheart_short_sword, flameheart_flail,
    steel_maul, dwarven_battle_axe, adamantine_long_sword,
    dragonsbane_warhammer, duelists_rapier,
    apprentices_staff, staff_of_magi, sturdy_quarterstaff,
    orb_of_chaos,
    half_plate_armor, full_plate_armor, robes_of_protection,
    tower_shield, kite_shield,
    great_helm, mages_circlet, hood_of_shadows,
    boots_of_speed, dwarven_stompers,
    spell_book, holy_symbol,
]

# Fold in any books (content/books/*.json) that declared themselves into
# a loot tier via "loot_tiers" -- see load_books(). Books with no
# "loot_tiers" entry are still reachable via get_book(book_id), just not
# handed out by random loot.
_LOOT_TIER_1.extend(_BOOKS_BY_TIER.get("tier_1", []))
_LOOT_TIER_2.extend(_BOOKS_BY_TIER.get("tier_2", []))
_LOOT_TIER_3.extend(_BOOKS_BY_TIER.get("tier_3", []))


def clone_item(template, count=1):
    """Return a clean deep copy of an item template, with its own `count`.

    Item templates are shared module-level objects (e.g. iron_short_sword,
    torch, meat) reused everywhere a fresh instance is needed -- loot
    tables, shops, starting equipment. If one of those templates is ever
    picked up off the ground, on_pickup() sets its `owner` to the picking
    Player directly on the shared template — so the template can end up
    permanently pointing at a live Player/game_instance (which holds
    pygame Font/Surface objects copy.deepcopy can't handle). Detach `owner`
    before copying and restore it right after, so we only ever copy the
    item's own data, never whoever happens to be holding it.

    Always clone a stackable template (Potion/Food/Junk/ammunition) before
    handing out more than one -- adding the same shared object to an
    inventory repeatedly would mutate the template's own `count` instead
    of creating independent stacks.
    """
    original_owner = template.owner
    template.owner = None
    try:
        item = copy.deepcopy(template)
    finally:
        template.owner = original_owner

    item.owner = None
    item.x = -1
    item.y = -1
    item.count = count
    return item


def _pick_from_tiers(level_number):
    """Pick one unclaimed item from a tier appropriate for the level."""
    if level_number <= 2:
        weights = [80, 18, 2]
    elif level_number <= 4:
        weights = [45, 40, 15]
    else:
        weights = [15, 35, 50]

    tiers = [_LOOT_TIER_1, _LOOT_TIER_2, _LOOT_TIER_3]
    available_tiers = [
        [item for item in tier if not item.unique or item.unique_id not in _CLAIMED_UNIQUE_ITEM_IDS]
        for tier in tiers
    ]
    viable = [index for index, tier in enumerate(available_tiers) if tier]
    if not viable:
        return None
    tier_index = random.choices(viable, weights=[weights[index] for index in viable], k=1)[0]
    return claim_unique_item(random.choice(available_tiers[tier_index]))


def generate_random_loot(level_number):
    """Generate loot for a regular chest.

    ~20% chance the chest is empty.
    Otherwise drops 1-2 items weighted toward the current dungeon tier.
    """
    # Empty chest — nothing found
    if random.random() < 0.20:
        return []

    num_items = random.choices([1, 2], weights=[70, 30], k=1)[0]
    loot = []
    for _ in range(num_items):
        item = _pick_from_tiers(level_number)
        if item is not None:
            loot.append(item)
    return loot


def generate_locked_loot(level_number):
    """Better loot for locked chests — always at least 1 item, skewed toward higher tiers.

    Locked chests should feel rewarding for spending Thieves' Tools and passing the DC check.
    """
    # Locked chests always have something (never empty) and lean toward tier 2/3
    boosted_level = level_number + 2
    num_items = random.choices([1, 2, 3], weights=[30, 50, 20], k=1)[0]
    loot = []
    for _ in range(num_items):
        item = _pick_from_tiers(boosted_level)
        if item is not None:
            loot.append(item)
    return loot
