import inspect

import pygame

from core.game import GameState
from entities import monster as monsters
from entities.player import XP_PROGRESSION
from items import items
from world.weather import WEATHER_TYPES
from world.world_time import TimeUnit

PLAYABLE_STATES = (GameState.DUNGEON, GameState.OVERWORLD, GameState.TAVERN)
SPAWN_STATES = (GameState.DUNGEON, GameState.OVERWORLD)
TABS = ("Player", "NPCs", "Encounters", "Dungeons", "Debug")
VISIBLE_ROWS = 14
DEBUG_DUNGEON_ID_BASE = -(1 << 62)


class DebugMenu:
    """F12 cheat menu for testing."""

    def __init__(self, game):
        self.game = game
        self.is_open = False
        self.tab = 0
        self.selected = 0
        self.entries = []
        self.path = []
        self.dungeon_spawn_serial = 0
        self.font = pygame.font.SysFont("consolas", 16)

    # -- input --------------------------------------------------------------

    def handle_event(self, event):
        """Returns True if the menu consumed the event."""
        if self.game.game_state not in PLAYABLE_STATES:
            self.is_open = False
            return False

        if event.type == pygame.KEYDOWN and event.key == pygame.K_F12:
            self.is_open = not self.is_open
            self._refresh()
            return True

        if not self.is_open:
            return False

        if event.type == pygame.KEYDOWN:
            self._handle_key(event.key)
            return True

        return event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEWHEEL)

    def _handle_key(self, key):
        if key == pygame.K_ESCAPE:
            self.is_open = False
        elif key in (pygame.K_LEFT, pygame.K_RIGHT, pygame.K_a, pygame.K_d):
            self.tab = (self.tab + (1 if key == pygame.K_RIGHT or key == pygame.K_d else -1)) % len(TABS)
            self.selected = 0
            self.path = []
            self._refresh()
        elif key == pygame.K_BACKSPACE:
            if self.path:
                folder = self.path.pop()
                self._refresh()
                self.selected = [label for label, _ in self.entries].index(f"{folder} >")
            else:
                self.is_open = False
                self.selected = 0
        elif key in (pygame.K_UP, pygame.K_DOWN, pygame.K_w, pygame.K_s):
            self.selected = (self.selected + (1 if key == pygame.K_DOWN or key == pygame.K_s else -1)) % len(self.entries)
        elif key == pygame.K_PAGEUP:
            self.selected = max(0, self.selected - VISIBLE_ROWS)
        elif key == pygame.K_PAGEDOWN:
            self.selected = min(len(self.entries) - 1, self.selected + VISIBLE_ROWS)
        elif key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.entries[self.selected][1]()

    def _log(self, text):
        self.game.message_log.add_message(f"Debug: {text}", (150, 220, 255))

    # -- entries ------------------------------------------------------------

    def _refresh(self):
        builders = (
            self._player_entries, self._npc_entries, self._encounter_entries,
            self._dungeon_entries, self._debug_entries,
        )
        self.entries = builders[self.tab]()

    def _time_tree(self):
        entries = {
            f"Advance {hours}h": lambda h=hours: self._advance_time(h * 60)
            for hours in (1, 6, 24)
        }
        for label, hour in (("dawn", 6), ("noon", 12), ("dusk", 18), ("midnight", 0)):
            entries[f"Skip to {label} ({hour:02d}:00)"] = lambda h=hour: self._skip_to(h)
        return entries

    def _player_entries(self):
        tree = {
            f"God mode: {'ON' if self.game.player.god_mode else 'OFF'}": self._toggle_god_mode,
            "Level up": lambda: self._level_up(1),
            "Level up x5": lambda: self._level_up(5),
            "Full heal": self._full_heal,
            "Fill hunger": self._fill_hunger,
            "Add 100 gold": self._add_gold,
            "Items": self._item_tree(),
        }
        return self._tree_entries(tree)

    def _tree_entries(self, tree):
        node = tree
        for folder in self.path:
            node = node[folder]
        return [
            (f"{key} >", lambda k=key: self._open_folder(k)) if isinstance(value, dict)
            else (key, value if callable(value) else lambda t=value: self._give_item(t))
            for key, value in sorted(node.items())
        ]

    def _item_tree(self):
        tree = {}
        for item in [*vars(items).values(), *items.BOOKS.values()]:
            if not isinstance(item, items.Item):
                continue
            if isinstance(item, (items.Chest, items.IndoorChest, items.OutdoorChest)):
                continue
            node = tree
            for folder in self._item_folders(item):
                node = node.setdefault(folder, {})
            node[item.name] = item
        return tree

    def _item_folders(self, item):
        if isinstance(item, items.Weapon):
            category = next(
                (name for name, names in items.WEAPON_CATEGORIES.items() if item.name in names), "Other"
            )
            return ("Weapons", category)
        if isinstance(item, items.Armor):
            return ("Armor", "Body")
        if isinstance(item, items.Helmet):
            return ("Armor", "Helmets")
        if isinstance(item, items.Boots):
            return ("Armor", "Boots")
        if item.name in items.ARMOR_CATEGORIES["Shield"]:
            return ("Armor", "Shields")
        folders = {
            items.OffHand: "Off-hand", items.Accessory: "Accessories", items.FocusItem: "Focus items",
            items.Potion: "Potions", items.Food: "Food", items.Tools: "Tools",
            items.Junk: "Junk", items.Book: "Books",
        }
        return (folders.get(type(item), "Misc"),)

    def _monster_tree(self):
        return {
            cls.__name__: lambda monster_class=cls: self._spawn_monster(monster_class)
            for _, cls in inspect.getmembers(monsters, inspect.isclass)
            if issubclass(cls, monsters.Monster)
            and list(inspect.signature(cls).parameters) == ["x", "y"]
        }

    def _weather_tree(self):
        return {
            f"{kind.title()}{' (current)' if kind == self.game.weather else ''}":
                lambda weather=kind: self._set_weather(weather)
            for kind in WEATHER_TYPES
        }

    def _npc_entries(self):
        return self._tree_entries(self._npc_tree())

    def _encounter_entries(self):
        return self._tree_entries(self._encounter_tree())

    def _encounter_tree(self):
        tree = {"Combat": {}, "Non-combat": {}}
        for scenario in sorted(self.game.world_encounter_scenarios, key=lambda item: item["id"]):
            category = "Combat" if scenario["is_combat"] else "Non-combat"
            label = scenario["id"].replace("world_encounter_", "").replace("_", " ").title()
            tree[category][label] = lambda encounter=scenario: self._trigger_world_encounter(encounter)
        return tree

    def _npc_tree(self):
        from entities.companions import CLERIC, FIGHTER, RANGER, ROGUE, WIZARD
        from entities.races import Human
        from entities.dungeon_npcs import DungeonHealer, DungeonMerchant, PrisonerNPC
        from world.structures import Blacksmith, Innkeeper, OwlbearCub, Priest, Shopkeeper, Townsfolk

        companions = {
            f"{companion_class.name} Companion": (
                lambda cls=companion_class: self._spawn_combat_companion(cls, Human)
            )
            for companion_class in (FIGHTER, RANGER, ROGUE, WIZARD, CLERIC)
        }
        companions["Escort Companion"] = lambda: self._spawn_escort_companion(Townsfolk)

        return {
            "Companions": companions,
            "Dungeon NPCs": {
                "Healer": lambda: self._spawn_dungeon_npc(DungeonHealer),
                "Merchant": lambda: self._spawn_dungeon_npc(DungeonMerchant),
                "Freed Prisoner": lambda: self._spawn_prisoner(PrisonerNPC),
            },
            "Encounter Victims": {
                f"{victim_type.replace('_', ' ').title()}": (
                    lambda preset=preset: self._spawn_encounter_victim(preset)
                )
                for victim_type, preset in sorted(self.game._victim_presets.items())
            },
            "Monsters": self._monster_tree(),
            "Town NPCs": {
                cls.__name__: lambda npc_class=cls: self._spawn_town_npc(npc_class)
                for cls in (Townsfolk, Blacksmith, Priest, Innkeeper, Shopkeeper, OwlbearCub)
            },
        }

    def _dungeon_entries(self):
        from world.dungeon_themes import THEMES

        return [
            (theme.name, lambda key=theme.key: self._spawn_dungeon(key))
            for theme in sorted(THEMES.values(), key=lambda theme: theme.name)
        ]

    def _debug_entries(self):
        state = "ON" if self.game.debug_show_pathfinding else "OFF"
        tree = {
            f"NPC/companion paths: {state}": self._toggle_pathfinding,
            "Time": self._time_tree(),
            "Weather": self._weather_tree(),
        }
        return self._tree_entries(tree)

    # -- actions ------------------------------------------------------------

    def _open_folder(self, folder):
        self.path.append(folder)
        self.selected = 0
        self._refresh()

    def _toggle_god_mode(self):
        player = self.game.player
        player.god_mode = not player.god_mode
        if player.god_mode:
            player.hp = player.max_hp
        self._refresh()
        self._log(f"god mode {'ON' if player.god_mode else 'OFF'}.")

    def _advance_time(self, minutes):
        self.game.stories.world_time.advance(minutes, TimeUnit.MINUTE)
        self.game.update_fov()
        self._log("time advanced.")

    def _skip_to(self, hour):
        clock = self.game.stories.world_time.clock
        now = clock.hour_of_day * 60 + clock.minute_of_hour
        self._advance_time((hour * 60 - now) % 1440 or 1440)

    def _set_weather(self, kind):
        self.game.weather_system.set_weather(kind)
        self._refresh()
        self._log(f"weather set to {kind}.")

    def _toggle_pathfinding(self):
        self.game.debug_show_pathfinding = not self.game.debug_show_pathfinding
        self._refresh()
        state = "ON" if self.game.debug_show_pathfinding else "OFF"
        self._log(f"NPC/companion pathfinding overlay {state}.")

    def _spawn_dungeon(self, theme_key):
        game = self.game
        if game.game_state == GameState.DUNGEON:
            game._snapshot_dungeon_level(game.current_level)
        elif game.game_state == GameState.OVERWORLD:
            game.overworld_player_pos = (game.player.x, game.player.y)

        self.dungeon_spawn_serial += 1
        game.current_dungeon_id = (DEBUG_DUNGEON_ID_BASE, self.dungeon_spawn_serial)
        game._debug_dungeon_theme_key = theme_key
        game.entered_dungeon_from_overworld = True
        game.game_state = GameState.OVERWORLD
        game.generate_level(1)
        self.is_open = False
        self.path = []
        self.selected = 0
        self._log(f"generated the {game._dungeon_theme().name}.")

    def _level_up(self, levels):
        player = self.game.player
        for _ in range(min(levels, 20 - player.level)):
            player.level_up(self.game)
            player.current_xp = max(player.current_xp, XP_PROGRESSION[player.level])
        self._log(f"level is now {player.level}.")

    def _full_heal(self):
        self.game.player.hp = self.game.player.max_hp
        self._log("HP restored.")

    def _fill_hunger(self):
        self.game.player.hunger = 100
        self._log("hunger filled.")

    def _add_gold(self):
        self.game.player.add_money(gold=100)
        self._log("added 100 gold.")

    def _give_item(self, template):
        player = self.game.player
        item = items.clone_item(template, count=10 if template.name == "Arrow" else 1)
        if not player.inventory.add_item(item):
            self._log("inventory is full.")
            return
        player.update_throw_knife_ability()
        player.update_arrow_shot_ability()
        player.update_spellbook_abilities()
        player.update_thieves_tools_ability()
        player.update_guard_ability()
        player.update_holy_symbol_abilities()
        self._log(f"added {template.name}.")

    def _spawn_monster(self, monster_class):
        game = self.game
        if game.game_state not in SPAWN_STATES:
            self._log("monsters only spawn in dungeons or the overworld.")
            return
        taken = {(entity.x, entity.y) for entity in game.entities if entity.alive}
        x, y = game._find_open_tile_near_player(taken)
        if (x, y) == (game.player.x, game.player.y):
            self._log("no open tile nearby.")
            return
        monster = monster_class(x, y)
        monster.roll_initiative()
        game.entities.append(monster)
        game.turn_order.append(monster)
        game._resort_turn_order_preserving_current()
        game.update_fov()
        self._log(f"spawned {monster.name}.")

    def _find_spawn_position(self, allowed_states, category):
        game = self.game
        if game.game_state not in allowed_states:
            places = " or ".join(allowed_states)
            self._log(f"{category} only spawn in {places}.")
            return None

        taken = {
            (entity.x, entity.y)
            for entity in game.entities
            if getattr(entity, "alive", True)
        }
        position = game._find_open_tile_near_player(taken)
        if position == (game.player.x, game.player.y):
            self._log("no open tile nearby.")
            return None
        return position

    def _register_npc(self, npc):
        game = self.game
        game.entities.append(npc)
        npc.roll_initiative()
        game.turn_order.append(npc)
        game._resort_turn_order_preserving_current()
        game.update_fov()
        self._log(f"spawned {npc.name}.")

    def _spawn_combat_companion(self, companion_class, race_class):
        position = self._find_spawn_position(SPAWN_STATES, "companions")
        if position is None:
            return

        from world.structures import Townsfolk

        source = Townsfolk(*position)
        source.char = None
        self.game.recruit_combat_companion(source, race_class(), companion_class)
        self.game.update_fov()
        self._log(f"spawned a {companion_class.name} companion.")

    def _spawn_escort_companion(self, townsfolk_class):
        position = self._find_spawn_position(SPAWN_STATES, "companions")
        if position is None:
            return

        source = townsfolk_class(*position)
        self.game.recruit_companion(source, reward_consequences=[], escort_hours=0)
        self.game.update_fov()
        self._log("spawned an escort companion.")

    def _spawn_dungeon_npc(self, npc_class):
        position = self._find_spawn_position((GameState.DUNGEON,), "dungeon NPCs")
        if position is None:
            return
        self._register_npc(npc_class(*position))

    def _spawn_prisoner(self, prisoner_class):
        position = self._find_spawn_position((GameState.DUNGEON,), "dungeon NPCs")
        if position is None:
            return
        prisoner = prisoner_class(*position)
        prisoner.has_been_freed = True
        self._register_npc(prisoner)

    def _spawn_encounter_victim(self, preset):
        position = self._find_spawn_position((GameState.OVERWORLD,), "encounter victims")
        if position is None:
            return

        from entities.dungeon_npcs import GuardVictim, make_encounter_victims

        victims = make_encounter_victims(preset, 1, [position])
        if not victims:
            self._log("could not create an encounter victim from its content preset.")
            return

        victim = victims[0]
        victim.debug_spawned = True
        self.game.entities.append(victim)
        if isinstance(victim, GuardVictim):
            victim.roll_initiative()
            self.game.turn_order.append(victim)
            self.game._resort_turn_order_preserving_current()
        self.game.update_fov()
        self._log(f"spawned encounter victim {victim.name}.")

    def _trigger_world_encounter(self, scenario):
        game = self.game
        if game.game_state != GameState.OVERWORLD:
            self._log("world encounters can only be started in the overworld.")
            return
        if game._world_encounter_target is not None or game._world_encounter_pending_stage_index is not None:
            self._log("finish the current world encounter before starting another.")
            return
        if game.companions:
            self._log("dismiss or finish escorting companions before starting a world encounter.")
            return

        game._world_encounter_target_victims = []
        game._world_encounter_story_id = game._create_world_encounter_story(scenario)
        game._world_encounter_cooldown = game.WORLD_ENCOUNTER_COOLDOWN_STEPS
        game._world_encounter_aftermath = None
        self.is_open = False
        self.path = []
        self.selected = 0
        game._enter_world_encounter_stage(scenario, 0)
        self._log(f"started the {scenario['id'].replace('world_encounter_', '').replace('_', ' ')} encounter.")

    def _spawn_town_npc(self, npc_class):
        position = self._find_spawn_position(
            (GameState.OVERWORLD, GameState.TAVERN), "town NPCs"
        )
        if position is None:
            return
        self._register_npc(npc_class(*position))

    # -- rendering ----------------------------------------------------------

    def draw(self, screen):
        if not self.is_open or self.game.game_state not in PLAYABLE_STATES:
            return

        line = self.font.get_linesize() + 4
        panel = pygame.Rect(0, 0, 560, line * (VISIBLE_ROWS + 4))
        panel.center = screen.get_rect().center
        pygame.draw.rect(screen, (18, 14, 18), panel)
        pygame.draw.rect(screen, (78, 64, 68), panel, 2)

        def text(value, x, y, color=(220, 220, 220)):
            surface = self.font.render(value, True, color)
            screen.blit(surface, (x, y))
            return surface.get_width()

        x = panel.x + 16
        for index, name in enumerate(TABS):
            color = (255, 215, 0) if index == self.tab else (130, 130, 140)
            x += text(name, x, panel.y + 10, color) + 24

        start = max(0, min(self.selected - VISIBLE_ROWS // 2, len(self.entries) - VISIBLE_ROWS))
        text(" > ".join(self.path), panel.x + 16, panel.y + 10 + line, (130, 130, 140))

        y = panel.y + 10 + line * 2
        for index in range(start, min(start + VISIBLE_ROWS, len(self.entries))):
            if index == self.selected:
                pygame.draw.rect(screen, (52, 32, 36), (panel.x + 8, y - 2, panel.width - 16, line))
            text(self.entries[index][0], panel.x + 16, y)
            y += line

        text("Enter: select  Backspace: back/close  Esc: close", panel.x + 16, panel.bottom - line, (130, 130, 140))