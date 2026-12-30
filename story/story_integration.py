"""
story_integration.py

Game-layer glue between Mithrim's narrative engine (story_framework,
trigger_system, condition_system, consequence_system, story_queue_manager,
story_failure_system, story_chain_system, world_time, story_content_loader)
and the existing Game class in game.py.

Nothing in the engine itself is modified. This module only:
  1. Implements ConditionContext / ExecutionContext as thin adapters over
     an existing Game instance (the "host" interface both systems expect).
  2. Boots every manager and loads all story JSON from content/stories/.
  3. Exposes a few fire_* helpers so game.py's existing event handlers
     (combat resolution, object interaction, dialogue, resting) can each
     add ONE line to notify the story engine, instead of the story engine
     needing to know anything about pygame/Game internals.

Usage from game.py (see integration notes at the bottom of this file):

    from story_integration import StorySystems

    # in Game.__init__, after self.player and self.message_log exist:
    self.stories = StorySystems(self)

    # in Game.update(dt):
    self.stories.update(dt)

    # wherever the player inspects a StoryObject:
    self.stories.fire_inspect(story_object, instigator=self.player)

    # wherever an NPC/monster dies:
    self.stories.fire_kill(npc, instigator=self.player)

    # wherever the player talks to an NPC:
    self.stories.fire_talk(npc, instigator=self.player)

    # wherever the player enters/leaves a named area or town:
    self.stories.fire_enter_area(area_id, instigator=self.player)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from story.story_framework import StoryEvent, StoryManager
from story.trigger_system import TriggerRule, TriggerSystem, TriggerType
from story.story_queue_manager import StoryQueueManager
from story.story_failure_system import StoryFailureManager, WorldScarRegistry
from story.story_chain_system import StoryChainManager
from world.world_time import WorldTimeManager, TimeUnit
from world.world_map import chunk_local_to_world_position
from story.story_content_loader import StoryContentLoader, DialogueLibrary
from core.backgrounds import BACKGROUNDS_BY_ID


# ---------------------------------------------------------------------------
# GameConditionContext -- read-only adapter (condition_system.ConditionContext)
# ---------------------------------------------------------------------------

class GameConditionContext:
    """
    Satisfies condition_system.ConditionContext by reading off an
    existing Game instance. Every method here is a thin lookup -- no
    story logic lives in this class, only "where does Game keep this".

    Falls back to conservative defaults (0 / False / empty) if a piece
    of state doesn't exist yet (e.g. before character creation), so
    condition evaluation never raises during menu/setup screens.
    """

    def __init__(self, game: Any, story_manager: StoryManager, scar_registry: WorldScarRegistry):
        self.game = game
        self.story_manager = story_manager
        self._scar_registry = scar_registry

    def get_player_level(self) -> int:
        player = getattr(self.game, "player", None)
        return getattr(player, "level", 1) if player else 1

    def get_faction_reputation(self, faction: str) -> float:
        reputations = getattr(self.game, "faction_reputations", {})
        return float(reputations.get(faction, 0.0))

    def is_npc_alive(self, npc_id: str) -> bool:
        registry = getattr(self.game, "npc_registry", {})
        npc = registry.get(npc_id)
        if npc is None:
            return False
        return getattr(npc, "hp", 1) > 0

    def has_item(self, item_id: str) -> int:
        player = getattr(self.game, "player", None)
        if player is None or not hasattr(player, "inventory"):
            return 0
        return sum(1 for item in player.inventory if getattr(item, "id", None) == item_id)

    def has_visited_area(self, area_id: str) -> bool:
        visited = getattr(self.game, "visited_areas", set())
        return area_id in visited

    def get_elapsed_time(self) -> float:
        world_time = getattr(self.game, "world_time", None)
        return float(world_time.clock.total_hours) if world_time else 0.0

    def has_world_scar(self, tag: str) -> bool:
        return self._scar_registry.has_scar(tag)


# ---------------------------------------------------------------------------
# GameExecutionContext -- mutating adapter (consequence_system.ExecutionContext)
# ---------------------------------------------------------------------------

class GameExecutionContext:
    """
    Satisfies consequence_system.ExecutionContext by mutating an existing
    Game instance. Same rule as GameConditionContext: pure plumbing, no
    story-specific behavior. Every method degrades gracefully (logs to
    the message log if present) rather than raising, since Consequence.
    execute() already wraps calls in try/except -- but a clean no-op is
    still better than an AttributeError bubbling up as a "failed" result.
    """

    def __init__(self, game: Any, story_manager: StoryManager):
        self.game = game
        self.story_manager = story_manager

    def _log(self, text: str, color: Tuple[int, int, int] = (200, 200, 255)) -> None:
        if getattr(self.game, "message_log", None) is not None:
            self.game.message_log.add_message(text, color)

    def reward_xp(self, amount: int) -> None:
        player = getattr(self.game, "player", None)
        if player is not None and hasattr(player, "gain_xp"):
            player.gain_xp(amount)
        self._log(f"You gain {amount} XP.", (150, 255, 180))

    def reward_gold(self, amount: int) -> None:
        player = getattr(self.game, "player", None)
        if player is not None:
            player.gold = getattr(player, "gold", 0) + amount
        self._log(f"You receive {amount} gold.", (255, 215, 0))

    def spawn_npc(self, npc_type: str, position: Tuple[float, float], data: Optional[Dict[str, Any]] = None) -> str:
        spawner = getattr(self.game, "spawn_story_npc", None)
        if spawner is None:
            return f"unspawned:{npc_type}"
        return spawner(npc_type, position, data or {})

    def spawn_merchant(self, merchant_type: str, position: Tuple[float, float], inventory: Optional[List[str]] = None) -> str:
        spawner = getattr(self.game, "spawn_story_merchant", None)
        if spawner is None:
            return f"unspawned:{merchant_type}"
        return spawner(merchant_type, position, inventory or [])

    def despawn_entity(self, entity_id: str) -> None:
        registry = getattr(self.game, "npc_registry", {})
        npc = registry.pop(entity_id, None)
        entities = getattr(self.game, "entities", None)
        if npc is not None and entities is not None and npc in entities:
            entities.remove(npc)

    def destroy_landmark(self, landmark_id: str) -> Dict[str, Any]:
        landmarks = getattr(self.game, "landmark_registry", {})
        landmark = landmarks.get(landmark_id)
        snapshot = {"existed": landmark is not None}
        if landmark is not None:
            landmarks.pop(landmark_id, None)
            self._log(f"{landmark_id} is destroyed.", (255, 120, 100))
        return snapshot

    def restore_landmark(self, landmark_id: str, snapshot: Dict[str, Any]) -> None:
        pass  # Landmark restoration is content-specific; no-op by default.

    def modify_reputation(self, faction: str, delta: float) -> None:
        reputations = self.game.__dict__.setdefault("faction_reputations", {})
        reputations[faction] = reputations.get(faction, 0.0) + delta
        sign = "+" if delta >= 0 else ""
        self._log(f"Reputation with {faction} {sign}{delta:g}.", (180, 180, 255))

    def give_item(self, item_id: str, count: int) -> None:
        giver = getattr(self.game, "give_item_to_player", None)
        if giver is not None:
            giver(item_id, count)
        self._log(f"You receive {item_id} x{count}.", (255, 255, 150))

    def remove_item(self, item_id: str, count: int) -> None:
        remover = getattr(self.game, "remove_item_from_player", None)
        if remover is not None:
            remover(item_id, count)

    def change_weather(self, weather_type: str) -> str:
        previous = getattr(self.game, "weather", "clear")
        self.game.weather = weather_type
        return previous

    def unlock_region(self, region_id: str) -> None:
        unlocked = self.game.__dict__.setdefault("unlocked_regions", set())
        unlocked.add(region_id)

    def lock_region(self, region_id: str) -> None:
        unlocked = getattr(self.game, "unlocked_regions", set())
        unlocked.discard(region_id)


# ---------------------------------------------------------------------------
# StorySystems -- the single object game.py talks to
# ---------------------------------------------------------------------------

class StorySystems:
    """
    Boots and owns every narrative-engine manager for one running game,
    loads all story content from content/stories/, and exposes small
    fire_* helpers so game.py's existing event handlers can notify the
    engine with a single call each.

    Construct once, in Game.__init__, after self.player exists (the
    condition/execution contexts read from self.game lazily, so player
    creation order relative to this constructor doesn't actually matter
    -- but keeping it after is clearer to read).
    """

    CONTENT_ROOT = "content/stories"

    def __init__(self, game: Any, content_root: Optional[str] = None):
        self.game = game
        self._background_quest_serial = 0

        self.trigger_system = TriggerSystem()
        self.story_manager = StoryManager(trigger_system=self.trigger_system)
        self.world_time = WorldTimeManager(trigger_system=self.trigger_system)
        self.queue_manager = StoryQueueManager(self.story_manager, world_time=self.world_time)
        self.scar_registry = WorldScarRegistry()
        self.failure_manager = StoryFailureManager(
            self.story_manager,
            queue_manager=self.queue_manager,
            world_time=self.world_time,
            registry=self.scar_registry,
        )
        self.chain_manager = StoryChainManager(self.story_manager, self.queue_manager)

        # Player turns accumulated since world_time last ticked forward by
        # a minute -- see advance_turn(). A whole-number counter (rather
        # than the old fractional-hours accumulator) means the clock only
        # ever moves in exact, whole minutes -- never a rounding-prone
        # fraction of one.
        self._turns_since_last_minute: int = 0

        self.condition_context = GameConditionContext(game, self.story_manager, self.scar_registry)
        self.execution_context = GameExecutionContext(game, self.story_manager)
        self.story_manager.set_condition_context(self.condition_context)
        self.story_manager.set_execution_context(self.execution_context)

        self.loader = StoryContentLoader(
            self.story_manager, queue_manager=self.queue_manager, failure_manager=self.failure_manager
        )
        self.dialogue: DialogueLibrary = self.loader.dialogue

        self.load_report = self.loader.load_directory(content_root or self.CONTENT_ROOT)
        self._log_load_report()
        self.loader.build_chains(self.chain_manager)

    # -- loading feedback ---------------------------------------------------

    def _log_load_report(self) -> None:
        log = getattr(self.game, "message_log", None)
        if log is None:
            return
        log.add_message(f"Loaded {len(self.load_report.loaded)} stories.", (150, 200, 255))
        for error in self.load_report.errors:
            log.add_message(f"Story load error: {error}", (255, 100, 100))

    # -- per-frame tick -------------------------------------------------------

    def update(self, dt: float) -> None:
        """
        Call once per frame from Game.update(). This is a turn-based
        game, so world time itself no longer moves here on a real-time
        clock -- see advance_turn(), called from game.py's next_turn()
        so world time only advances with actual player actions (moving,
        fighting, waiting, ...) or explicit rest (fire_rest()), never
        with real wall-clock time. This still runs every frame so the
        queue manager keeps re-checking activation requirements (e.g.
        distance) against the player's latest position as they walk,
        independent of whether a full turn has completed yet.
        """
        self.queue_manager.update(
            player_level=self.condition_context.get_player_level(),
            player_position=self._player_position(),
        )

    def advance_turn(self, moves_per_minute: Optional[int] = None) -> None:
        """
        Advance world time by one player turn. Call once per player turn
        -- see game.py's next_turn(), guarded to only fire when the
        entity that just acted was the player -- so world time in this
        turn-based game moves with player actions rather than real time.
        `moves_per_minute` falls back to `game.moves_per_minute` (a
        pacing knob, not a design decision made here) if not given; a
        turn is a no-op if neither is set.

        Turns accumulate in `_turns_since_last_minute`; once
        `moves_per_minute` of them have passed, the world clock ticks
        forward by exactly one minute (TimeUnit.MINUTE, not HOUR --
        advancing by whole hours here was the old bug that made world
        time visibly crawl in hour-sized jumps instead of ticking
        smoothly with the player's moves).
        """
        moves_per_minute = moves_per_minute if moves_per_minute is not None else getattr(self.game, "moves_per_minute", 0)
        if not moves_per_minute:
            return
        self._turns_since_last_minute += 1
        if self._turns_since_last_minute >= moves_per_minute:
            self._turns_since_last_minute -= moves_per_minute
            self.world_time.advance(1, TimeUnit.MINUTE)

    def _player_position(self) -> Optional[Tuple[float, float]]:
        """
        Global overworld tile position for ActivationRequirement distance
        checks, or None if there isn't a meaningful one right now.

        self.game.player.x/.y are chunk-local (see world_map.py's
        chunk_local_to_world_position() docstring) -- they only mean
        "a place in the world" once combined with
        self.game.overworld_chunk_coord and converted. Outside the
        OVERWORLD state (character creation, a dungeon, a menu) there is
        no meaningful overworld position to report, so this returns None
        rather than a stale/misleading chunk-local pair; a None position
        makes ActivationRequirement.distance_satisfied() fail closed,
        exactly like the "no player yet" case already does.
        """
        player = getattr(self.game, "player", None)
        if player is None:
            return None

        game_state = getattr(self.game, "game_state", None)
        if getattr(game_state, "name", None) != "OVERWORLD":
            return None

        chunk_coord = getattr(self.game, "overworld_chunk_coord", (0, 0))
        local_position = (getattr(player, "x", 0.0), getattr(player, "y", 0.0))
        return chunk_local_to_world_position(chunk_coord, local_position)

    # -- fire_* helpers, one per gameplay event game.py already handles -----

    def fire_inspect(self, story_object: Any, instigator: Any = None, **data: Any) -> None:
        self.trigger_system.fire(TriggerType.INSPECT_OBJECT, target=story_object, instigator=instigator, **data)

    def fire_talk(self, npc: Any, instigator: Any = None, **data: Any) -> None:
        self.trigger_system.fire(TriggerType.TALK_NPC, target=npc, instigator=instigator, **data)
        recruited = getattr(self.game, "combat_companions", [])
        escorts = getattr(self.game, "companions", [])
        if (
            (npc in recruited or npc in escorts)
            and getattr(npc, "background_id", None)
            and not getattr(npc, "background_quest_started", False)
        ):
            self.start_background_quest(npc.background_id, npc, is_companion=True)

    def start_background_quest(self, background_id: str, owner: Any, is_companion: bool = False):
        """Start a background story with a temporary talk-to-advance test loop."""
        background = BACKGROUNDS_BY_ID.get(background_id)
        if background is None:
            raise ValueError(f"Unknown character background: {background_id!r}")

        existing_id = getattr(owner, "background_quest_id", None)
        existing_story = self.story_manager.get_story(existing_id) if existing_id else None
        if existing_story is not None and existing_story.state.value == "active":
            return self.story_manager.get_director(existing_id)

        self._background_quest_serial += 1
        role = "companion" if is_companion else "player"
        story_id = f"background_{role}_{self._background_quest_serial}_{background.id}"
        director = self.story_manager.create_story(story_id=story_id, stage_count=2)
        story = director.story
        story.set_flag("background_id", background.id)
        story.set_flag("background_name", background.name)
        story.set_flag("quest_title", background.quest_title)
        story.set_flag("quest_intro", background.quest_intro)
        story.set_flag("background_first_lead", background.quest_objective)
        story.set_flag("owner_name", getattr(owner, "name", "Unknown"))
        story.set_flag("is_companion_quest", is_companion)

        objectives = (
            "Talk to any character once to advance this test quest.",
            "Defeat an enemy to complete this test quest.",
        )
        story.set_flag("quest_objectives", objectives)
        story.set_flag("quest_objective", objectives[0])
        story.add_trigger_rule(TriggerRule(
            trigger_type=TriggerType.TALK_NPC,
            min_stage=0,
            max_stage=0,
            rule_id=f"{story_id}_first_conversation",
        ))
        story.add_trigger_rule(TriggerRule(
            trigger_type=TriggerType.KILL_NPC,
            min_stage=1,
            max_stage=1,
            rule_id=f"{story_id}_defeat_enemy",
        ))

        def _on_stage_advanced(active_story: Any, stage: int, **_: Any) -> None:
            objective = objectives[stage]
            active_story.set_flag("quest_objective", objective)
            log = getattr(self.game, "message_log", None)
            if log is not None:
                log.add_message(f"Quest updated: {objective}", (180, 220, 180))

        def _on_completed(completed_story: Any, **_: Any) -> None:
            log = getattr(self.game, "message_log", None)
            if log is not None:
                log.add_message(
                    f"Personal quest complete: {background.quest_title}.",
                    (220, 190, 130),
                )
            self.execution_context.reward_xp(25)

        director.on(StoryEvent.STAGE_ADVANCED, _on_stage_advanced)
        director.on(StoryEvent.STORY_COMPLETED, _on_completed)
        if not director.start():
            raise RuntimeError(f"Could not start background quest {story_id!r}")

        owner.background_quest_id = story_id
        owner.background_quest_started = True
        log = getattr(self.game, "message_log", None)
        if log is not None:
            title = f"{getattr(owner, 'name', 'Your past')}: {background.quest_title}" if is_companion else background.quest_title
            log.add_message(f"Personal quest started: {title}.", (220, 190, 130))
            log.add_message(background.quest_intro, (200, 200, 255))
            log.add_message(f"First lead: {background.quest_objective}", (180, 220, 180))
            log.add_message(objectives[0], (180, 220, 180))
        return director

    def fire_kill(self, npc: Any, instigator: Any = None, **data: Any) -> None:
        self.trigger_system.fire(TriggerType.KILL_NPC, target=npc, instigator=instigator, **data)

    def fire_loot(self, story_object: Any, instigator: Any = None, **data: Any) -> None:
        self.trigger_system.fire(TriggerType.LOOT_OBJECT, target=story_object, instigator=instigator, **data)

    def fire_enter_area(self, area_id: str, instigator: Any = None, **data: Any) -> None:
        self.trigger_system.fire(TriggerType.ENTER_AREA, location=area_id, instigator=instigator, **data)
        visited = self.game.__dict__.setdefault("visited_areas", set())
        visited.add(area_id)

    def fire_leave_area(self, area_id: str, instigator: Any = None, **data: Any) -> None:
        self.trigger_system.fire(TriggerType.LEAVE_AREA, location=area_id, instigator=instigator, **data)

    def fire_read_journal(self, story_object: Any, instigator: Any = None, **data: Any) -> None:
        self.trigger_system.fire(TriggerType.READ_JOURNAL, target=story_object, instigator=instigator, **data)

    def fire_rest(self, hours: int, instigator: Any = None) -> None:
        """Convenience for inn/camp resting: advances world time directly
        (rather than through the per-frame hours_per_tick accumulator)
        and fires SLEEP so any story reacting to "the player slept" sees it."""
        self.world_time.advance(hours, TimeUnit.HOUR)
        self.trigger_system.fire(TriggerType.SLEEP, instigator=instigator, hours=hours)
        # A proper rest eases the party's mood one tier faster than the
        # passive per-turn decay alone would (see companions.py's
        # CombatCompanion.recover_mood()/mood_recovery_timer).
        for companion in getattr(self.game, "combat_companions", []):
            companion.recover_mood(self.game)

    def get_dialogue(self, story_id: str, node_id: str):
        return self.dialogue.get(story_id, node_id)


# ---------------------------------------------------------------------------
# Integration notes for game.py (apply by hand -- nothing here is auto-patched)
# ---------------------------------------------------------------------------
#
# 1. Import, near the other top-level imports:
#
#       from story_integration import StorySystems
#
# 2. In Game.__init__, after self.player / self.message_log are set up:
#
#       self.stories = StorySystems(self)
#
# 3. In Game.update(self, dt), anywhere after the world-state is settled
#    for the frame:
#
#       self.stories.update(dt)
#
# 4. Wherever the player currently interacts with a world object that
#    should be story-aware (e.g. the existing "inspect"/"E to interact"
#    handler), after resolving whichever StoryObject was targeted:
#
#       if isinstance(target, StoryObject):
#           target.inspect(self.stories.story_manager)   # advances the story itself
#           self.stories.fire_inspect(target, instigator=self.player)  # notifies TriggerRules
#
# 5. Wherever a monster/NPC's death is finalized (hp <= 0 resolution):
#
#       self.stories.fire_kill(monster, instigator=self.player, group_id=getattr(monster, "group_id", None))
#
# 6. Wherever dialogue with an NPC starts:
#
#       self.stories.fire_talk(npc, instigator=self.player)
#
# 7. Optional -- if/when a `game.hours_per_tick` attribute exists (an
#    accumulator that turns real playtime or turn-count into whole game
#    hours), StorySystems.update() will advance world_time automatically.
#    Until then, call self.stories.fire_rest(hours) explicitly at
#    inn/camp rest points, which is the only place most stories care
#    about elapsed time anyway (missed deadlines, decay, relocation).
#
# None of these calls require game.py to import anything from the story
# engine directly -- only story_integration.StorySystems and, at call
# site 4, the StoryObject base class from story.story_object if isinstance
# checks are wanted (a plain getattr(target, "story_id", None) check
# works too, and avoids that import entirely).