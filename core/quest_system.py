import json
import random
import uuid
from pathlib import Path

from items.items import QuestParchment, QuestTrophy
from world.tile import mountain
from world.water_features import is_water_tile
from world.world_map import chunk_local_to_world_position


QUEST_CONTENT_ROOT = Path(__file__).resolve().parents[1] / "content" / "quests"


def load_quest_definitions(content_root=QUEST_CONTENT_ROOT):
    """Load and validate quest definitions from the quest content directory."""
    content_root = Path(content_root)
    definitions = {}
    for path in sorted(content_root.rglob("*.json")):
        try:
            definition = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"Unable to load quest definition {path}: {error}") from error

        if not isinstance(definition, dict):
            raise ValueError(f"Quest definition {path} must contain a JSON object")
        quest_id = definition.get("id")
        if not isinstance(quest_id, str) or not quest_id:
            raise ValueError(f"Quest definition {path} must have a non-empty id")
        if quest_id in definitions:
            raise ValueError(f"Duplicate quest id {quest_id!r} in {path}")
        quest_type = definition.get("type")
        if quest_type not in ("location_bounty", "location_gather"):
            raise ValueError(f"Unsupported quest type in {path}: {definition.get('type')!r}")

        for section_name in ("location", "objective", "turn_in", "reward", "messages", "poster"):
            if not isinstance(definition.get(section_name), dict):
                raise ValueError(f"Quest definition {path} must include a {section_name!r} object")
        activity_section = "encounter" if quest_type == "location_bounty" else "gather"
        if not isinstance(definition.get(activity_section), dict):
            raise ValueError(f"Quest definition {path} must include an {activity_section!r} object")
        required_fields = {
            "location": ("excluded_biomes",),
            "objective": ("item_name", "item_description", "required_count"),
            "turn_in": ("location", "innkeeper", "encounter_complete_message", "reported_message"),
            "reward": ("gold", "message"),
            "messages": (
                "inventory_full", "no_safe_destination", "accepted", "trophy_drop",
                "abandoned", "progress_location", "progress_items", "travel_hint",
                "defeat_hint", "collect_hint",
            ),
            "poster": ("title", "task", "graphic", "description"),
        }
        required_fields[activity_section] = (
            ("monster", "count", "spawn_radius", "arrival_message", "no_spawn_message")
            if quest_type == "location_bounty"
            else ("spawn_radius", "arrival_message", "no_spawn_message")
        )
        if quest_type == "location_gather":
            required_fields["objective"] += ("item_char",)
        for section_name, fields in required_fields.items():
            missing = [field for field in fields if field not in definition[section_name]]
            if missing:
                raise ValueError(
                    f"Quest definition {path} is missing {section_name} fields: {', '.join(missing)}"
                )
        for field in ("title", "description"):
            if not isinstance(definition.get(field), str) or not definition[field]:
                raise ValueError(f"Quest definition {path} must have a non-empty {field}")
        for field in required_fields["poster"]:
            value = definition["poster"][field]
            if not isinstance(value, str) or not value:
                raise ValueError(f"Quest definition {path} poster.{field} must be a non-empty string")
        numeric_fields = [
            ("location", "max_chunk_distance"),
            ("location", "trigger_radius"),
            ("objective", "required_count"),
            ("reward", "gold"),
            (activity_section, "spawn_radius"),
        ]
        if quest_type == "location_bounty":
            numeric_fields.append(("encounter", "count"))
        for section, field in numeric_fields:
            value = definition[section].get(field)
            if type(value) is not int or value < 0:
                raise ValueError(f"Quest definition {path} has invalid {section}.{field}: {value!r}")
        if quest_type == "location_bounty" and definition["encounter"]["count"] < 1:
            raise ValueError(f"Quest definition {path} encounter.count must be at least 1")
        if definition["objective"]["required_count"] < 1:
            raise ValueError(f"Quest definition {path} objective.required_count must be at least 1")
        if not isinstance(definition["location"].get("excluded_biomes"), list):
            raise ValueError(f"Quest definition {path} location.excluded_biomes must be a list")
        if quest_type == "location_bounty" and not isinstance(definition["encounter"].get("monster"), str):
            raise ValueError(f"Quest definition {path} encounter.monster must be a string")
        string_fields = {
            "objective": ("item_name", "item_description"),
            "turn_in": ("location", "innkeeper", "encounter_complete_message", "reported_message"),
            "reward": ("message",),
            "messages": required_fields["messages"],
            activity_section: (
                ("monster", "arrival_message", "no_spawn_message")
                if quest_type == "location_bounty"
                else ("arrival_message", "no_spawn_message")
            ),
        }
        if quest_type == "location_gather":
            string_fields["objective"] += ("item_char",)
        for section_name, fields in string_fields.items():
            for field in fields:
                if not isinstance(definition[section_name][field], str):
                    raise ValueError(
                        f"Quest definition {path} {section_name}.{field} must be a string"
                    )
        if not all(isinstance(biome, str) for biome in definition["location"]["excluded_biomes"]):
            raise ValueError(f"Quest definition {path} location.excluded_biomes must contain strings")
        for field in ("exclude_water", "exclude_mountain_tiles", "exclude_structures"):
            if not isinstance(definition["location"].get(field), bool):
                raise ValueError(f"Quest definition {path} location.{field} must be a boolean")
        if quest_type == "location_bounty":
            minimum_distance = definition["encounter"].get("minimum_distance_from_destination", 1)
            if type(minimum_distance) is not int or minimum_distance < 0:
                raise ValueError(
                    f"Quest definition {path} has invalid encounter.minimum_distance_from_destination: "
                    f"{minimum_distance!r}"
                )

        definitions[quest_id] = definition

    if not definitions:
        raise FileNotFoundError(f"No quest definitions found under {content_root}")
    return definitions


class QuestManager:
    """Runs quests loaded from JSON definitions."""

    def __init__(self, definitions=None):
        self.quest_definitions = definitions if definitions is not None else load_quest_definitions()
        if not self.quest_definitions:
            raise ValueError("QuestManager requires at least one quest definition")
        self.quest_id = sorted(self.quest_definitions)[0]
        self.status = "available"
        self.parchment = None
        self.run_id = None
        self.destination_chunk = None
        self.destination_position = None
        self.encounter_started = False
        self.location_complete = False
        self.encounter_monster_ids = set()
        self._spawn_retry_notified = False

    @property
    def definition(self):
        return self.quest_definitions[self.quest_id]

    @property
    def title(self):
        return self.definition["title"]

    @property
    def description(self):
        return self.definition["description"]

    @property
    def objective_name(self):
        return self.definition["objective"]["item_name"]

    @property
    def objective_display_name(self):
        return self.definition["objective"].get("display_name", self.objective_name)

    @property
    def required_count(self):
        return self.definition["objective"]["required_count"]

    @property
    def reward_gold(self):
        return self.definition["reward"]["gold"]

    @property
    def world_marker_position(self):
        if self.status != "active" or self.encounter_started or self.location_complete:
            return None
        if self.destination_chunk is None or self.destination_position is None:
            return None
        return chunk_local_to_world_position(self.destination_chunk, self.destination_position)

    def local_marker_position(self, chunk_coord):
        if self.destination_chunk != chunk_coord:
            return None
        return self.world_marker_position and self.destination_position

    def trophy_count(self, player):
        return sum(
            item.count
            for item in player.inventory.items
            if isinstance(item, QuestTrophy) and item.quest_id == self.run_id
        )

    def can_report_at(self, location_id):
        return self.definition["turn_in"]["location"] == location_id

    def can_claim_reward_at(self, npc_id):
        return self.definition["turn_in"]["innkeeper"] == npc_id

    def _find_destination(self, game, board_chunk):
        location = self.definition["location"]
        excluded_biomes = set(location["excluded_biomes"])
        candidates = []
        max_distance = location["max_chunk_distance"]
        for dy in range(-max_distance, max_distance + 1):
            for dx in range(-max_distance, max_distance + 1):
                distance = max(abs(dx), abs(dy))
                if distance == 0:
                    continue
                chunk_coord = (board_chunk[0] + dx, board_chunk[1] + dy)
                if "ocean" in excluded_biomes and game.world_map.is_ocean_at(chunk_coord):
                    continue
                biome = game.world_map.biome_at(chunk_coord)
                if getattr(biome, "value", str(biome)) in excluded_biomes:
                    continue
                candidates.append((distance, chunk_coord))

        random.shuffle(candidates)
        candidates.sort(key=lambda candidate: candidate[0])

        for _, chunk_coord in candidates:
            chunk = game._ensure_overworld_chunk(chunk_coord)
            game_map = chunk["map"]
            structure_positions = chunk.get("structure_positions", set())
            activity = (
                self.definition["encounter"]
                if self.definition["type"] == "location_bounty"
                else self.definition["gather"]
            )
            site_count = (
                activity["count"]
                if self.definition["type"] == "location_bounty"
                else self.required_count
            )
            occupied = {
                (entity.x, entity.y)
                for entity in chunk["population"]
                if getattr(entity, "alive", True)
            }
            land_positions = {
                (x, y)
                for y in range(game_map.height)
                for x in range(game_map.width)
                if (not location.get("exclude_structures", True) or (x, y) not in structure_positions)
                and (x, y) not in occupied
                and game_map.is_walkable(x, y)
                and (not location.get("exclude_water", True) or not is_water_tile(game_map.tiles[y][x]))
                and (not location.get("exclude_mountain_tiles", True) or game_map.tiles[y][x] is not mountain)
            }
            if len(land_positions) < site_count + 1:
                continue

            sites = list(land_positions)
            random.shuffle(sites)
            spawn_radius = activity["spawn_radius"]
            for x, y in sites:
                nearby_spawn_sites = sum(
                    (x + dx, y + dy) in land_positions
                    for dy in range(-spawn_radius, spawn_radius + 1)
                    for dx in range(-spawn_radius, spawn_radius + 1)
                    if max(abs(dx), abs(dy)) > 1
                )
                if nearby_spawn_sites >= site_count:
                    return chunk_coord, (x, y)

        return None

    def accept(self, game, board_chunk, quest_id=None):
        if self.status != "available":
            return False
        if quest_id is not None:
            if quest_id not in self.quest_definitions:
                raise ValueError(f"Unknown quest id: {quest_id}")
            self.quest_id = quest_id

        definition = self.definition
        messages = definition["messages"]
        if len(game.player.inventory.items) >= game.player.inventory.capacity:
            game.message_log.add_message(
                messages["inventory_full"],
                (255, 100, 100),
            )
            return False

        destination = self._find_destination(game, board_chunk)
        if destination is None:
            game.message_log.add_message(
                messages["no_safe_destination"],
                (255, 180, 100),
            )
            return False

        self.destination_chunk, self.destination_position = destination
        self.run_id = uuid.uuid4().hex
        location_hint = definition.get("parchment_hint", "").format(
            max_chunk_distance=definition["location"]["max_chunk_distance"]
        )
        parchment_description = definition["description"]
        if location_hint:
            parchment_description += f"\n\n{location_hint}"
        parchment = QuestParchment(
            self.run_id,
            self.title,
            parchment_description,
        )
        if not game.player.inventory.add_item(parchment):
            self._reset()
            game.message_log.add_message(
                messages["inventory_full"],
                (255, 100, 100),
            )
            return False

        self.parchment = parchment
        self.status = "active"
        game.minimap_needs_redraw = True
        game.message_log.add_message(
            messages["accepted"].format(title=self.title),
            (230, 210, 160),
        )
        return True

    def on_player_moved(self, game):
        if (
            self.status != "active"
            or self.encounter_started
            or self.destination_chunk != game.overworld_chunk_coord
        ):
            return False

        x, y = self.destination_position
        trigger_radius = self.definition["location"]["trigger_radius"]
        if max(abs(game.player.x - x), abs(game.player.y - y)) > trigger_radius:
            return False

        if self.definition["type"] == "location_gather":
            found_items = game.spawn_quest_location_gatherables(
                self.run_id,
                self.destination_position,
                self.definition,
            )
            required_count = self.required_count
            activity = self.definition["gather"]
        else:
            found_items = game.spawn_quest_location_encounter(
                self.run_id,
                self.destination_position,
                self.definition,
            )
            required_count = self.definition["encounter"]["count"]
            activity = self.definition["encounter"]
        if len(found_items) < required_count:
            if not self._spawn_retry_notified:
                game.message_log.add_message(
                    activity["no_spawn_message"],
                    (255, 180, 100),
                )
                self._spawn_retry_notified = True
            return False

        self.encounter_started = True
        self.encounter_monster_ids = {id(monster) for monster in found_items} if self.definition["type"] == "location_bounty" else set()
        if self.definition["type"] == "location_gather":
            self.location_complete = True
        self._spawn_retry_notified = False
        game.minimap_needs_redraw = True
        game.message_log.add_message(
            activity["arrival_message"],
            (180, 220, 255) if self.definition["type"] == "location_gather" else (255, 120, 80),
        )
        return True

    def record_monster_kill(self, monster, game):
        if getattr(monster, "_quest_kill_reported", False):
            return
        if (
            self.status != "active"
            or self.definition["type"] != "location_bounty"
            or getattr(monster, "quest_run_id", None) != self.run_id
        ):
            return
        monster._quest_kill_reported = True

        trophy = QuestTrophy(
            self.run_id,
            self.definition["objective"]["item_name"],
            self.definition["objective"]["item_description"],
        )
        trophy.x = monster.x
        trophy.y = monster.y
        game.game_map.items_on_ground.append(trophy)
        game.message_log.add_message(
            self.definition["messages"]["trophy_drop"].format(item_name=self.objective_name),
            (0, 255, 255),
        )

        self.encounter_monster_ids.discard(id(monster))
        if self.encounter_started and not self.encounter_monster_ids:
            self.location_complete = True
            game.minimap_needs_redraw = True
            game.message_log.add_message(
                self.definition["turn_in"]["encounter_complete_message"],
                (180, 220, 255),
            )

    def report(self, game, location_id):
        if (
            self.status != "active"
            or not self.can_report_at(location_id)
            or not self.location_complete
            or self.trophy_count(game.player) < self.required_count
        ):
            return False

        remaining = self.required_count
        for item in list(game.player.inventory.items):
            if not isinstance(item, QuestTrophy) or item.quest_id != self.run_id:
                continue
            turned_in = min(item.count, remaining)
            item.count -= turned_in
            remaining -= turned_in
            if item.count == 0:
                game.player.inventory.remove_item(item)
            if remaining == 0:
                break

        self.status = "reported"
        game.minimap_needs_redraw = True
        game.message_log.add_message(
            self.definition["turn_in"]["reported_message"],
            (180, 220, 255),
        )
        return True

    def abandon(self, game):
        if self.status not in ("active", "reported"):
            return False

        run_id = self.run_id
        for item in list(game.player.inventory.items):
            if getattr(item, "quest_id", None) == run_id:
                game.player.inventory.remove_item(item)

        maps = [chunk["map"] for chunk in game.overworld_chunks.values()]
        if game.game_map not in maps:
            maps.append(game.game_map)
        for game_map in maps:
            game_map.items_on_ground = [
                item for item in game_map.items_on_ground
                if getattr(item, "quest_id", None) != run_id
            ]
        for chunk in game.overworld_chunks.values():
            chunk["population"] = [
                entity for entity in chunk.get("population", [])
                if getattr(entity, "quest_run_id", None) != run_id
            ]
        game.entities = [
            entity for entity in game.entities
            if getattr(entity, "quest_run_id", None) != run_id
        ]
        game.turn_order = [
            entity for entity in game.turn_order
            if getattr(entity, "quest_run_id", None) != run_id
        ]

        self._reset()
        game.minimap_needs_redraw = True
        game.message_log.add_message(
            self.definition["messages"]["abandoned"].format(title=self.title),
            (180, 180, 180),
        )
        return True

    def claim_reward(self, game, npc_id):
        if self.status != "reported" or not self.can_claim_reward_at(npc_id):
            return False

        reward_gold = self.reward_gold
        game.player.add_money(gold=reward_gold)
        if self.parchment is not None:
            game.player.inventory.remove_item(self.parchment)
            if self.parchment in game.game_map.items_on_ground:
                game.game_map.items_on_ground.remove(self.parchment)
        self._reset()
        game.message_log.add_message(
            self.definition["reward"]["message"].format(gold=reward_gold, title=self.title),
            (255, 215, 0),
        )
        return True

    def _reset(self):
        self.status = "available"
        self.parchment = None
        self.run_id = None
        self.destination_chunk = None
        self.destination_position = None
        self.encounter_started = False
        self.location_complete = False
        self.encounter_monster_ids.clear()
        self._spawn_retry_notified = False
