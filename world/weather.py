import math
import random

import pygame

import config
from world.lighting import combine_tints
from world.water_features import is_water_tile
from world.world_map import chunk_local_to_world_position

# name: (rain intensity, wind range in px/s, duration range in game minutes)
WEATHER_TYPES = {
    "clear": (0.0, (10, 40), (40, 150)),
    "rain": (0.55, (40, 110), (20, 60)),
    "storm": (1.0, (150, 260), (10, 30)),
}
NEXT_WEATHER = {
    "clear": (("rain", "storm"), (75, 25)),
    "rain": (("clear", "storm"), (75, 25)),
    "storm": (("rain", "clear"), (70, 30)),
}
WEATHER_MESSAGES = {
    "clear": "The rain tapers off.",
    "rain": "Rain begins to fall.",
    "storm": "The wind rises as a storm rolls in.",
}
CLEAR_SPELL_SCALE = {"swamp": 0.6, "forest": 0.8}
SHELTER_TILE_NAMES = {
    "Floor", "Tavern Floor", "Tavern Kitchen Floor", "Door", "Wood Plank", "Ladder",
    "Table", "Chair", "Bed", "Shelf", "Shelf Two", "Shelf Three", "Fireplace", "Forge", "Anvil",
    "Bar Counter", "Bar Counter Two", "Bar Counter Three", "Bar Counter Four",
    "Bar Counter Five", "Bar Counter Six", "Tavern Crate", "Tavern Barrel", "Tavern Barrel Two",
    "Tavern Cobweb", "Cobweb", "Rubble", "Bones", "Altar", "Dungeon Pillar", "Dungeon Entrance",
    "Campfire", "Fence Gate", "Sail", "Sail Left", "Sail Right", "Tree", "Giant Tree", "Lone Tree"
}

MAX_DROPS_PER_PIXEL = 1 / 1400
OVERCAST_TINT = (165, 175, 200)
WET_TINT = (176, 184, 202)
WET_MINUTES = 8
DRY_MINUTES = 30
PUDDLE_CHANCE = 14


def _scaled_tint(target, amount, steps):
    """Quantized so the tile renderer only ever sees a handful of tints."""
    amount = round(amount * steps) / steps
    if amount <= 0:
        return None
    return tuple(round(255 + (channel - 255) * amount) for channel in target) + (255,)


class WeatherSystem:
    def __init__(self, game, outdoor_state):
        self.game = game
        self.outdoor_state = outdoor_state
        self.rng = random.Random(game.world_seed)
        self.intensity = 0.0
        self.wetness = 0.0
        self.wind = 0.0
        self.lightning_flashes = True

        self._kind = game.weather
        self._base_wind = 20.0
        self._next_change = None
        self._last_minute = None
        self._time = 0.0
        self._dt = 0.0
        self._fx = random.Random()
        self._strike_in = 6.0
        self._flash_age = None
        self._thunder_in = None

        self._drops = []
        self._layer = None
        self._puddles = {}

    @property
    def is_outdoors(self):
        return self.game._environment_state == self.outdoor_state

    def _profile(self):
        return WEATHER_TYPES.get(self.game.weather, WEATHER_TYPES["clear"])

    def _now(self):
        clock = self.game.stories.world_time.clock
        return clock.day * 1440 + clock.hour_of_day * 60 + clock.minute_of_hour

    def _announce(self, text):
        if self.is_outdoors:
            self.game.message_log.add_message(text, (150, 180, 220))

    def _start(self, kind, now):
        self.game.weather = self._kind = kind
        _, wind_range, duration_range = self._profile()
        duration = self.rng.uniform(*duration_range)
        if kind == "clear":
            biome = self.game.get_chunk_biome(self.game.overworld_chunk_coord)
            duration *= CLEAR_SPELL_SCALE.get(biome.value, 1.0)
        self._next_change = now + duration
        self._base_wind = self.rng.choice((-1, 1)) * self.rng.uniform(*wind_range)

    def set_weather(self, kind):
        self._start(kind, self._now())

    def cycle(self):
        kinds = list(WEATHER_TYPES)
        current = kinds.index(self.game.weather) if self.game.weather in kinds else 0
        kind = kinds[(current + 1) % len(kinds)]
        self.set_weather(kind)
        self._announce(f"Debug: weather set to {kind}")

    def update(self, dt):
        if self.game.player is None:
            return
        dt = self._dt = min(dt, 0.05)
        self._time += dt
        self._update_schedule()

        target = self._profile()[0]
        step = 0.25 * dt
        self.intensity += max(-step, min(step, target - self.intensity))

        gust = 1.0 + 0.25 * math.sin(self._time * 0.7) + 0.15 * math.sin(self._time * 2.3)
        self.wind += (self._base_wind * gust - self.wind) * min(1.0, dt * 2)

        self._update_lightning(dt)

    def _update_schedule(self):
        now = self._now()
        if self._last_minute is None or now < self._last_minute:
            self._start(self.game.weather, now)
            self._last_minute = now

        elapsed = now - self._last_minute
        self._last_minute = now
        if elapsed:
            rate = 1 / WET_MINUTES if self._profile()[0] else -1 / DRY_MINUTES
            self.wetness = max(0.0, min(1.0, self.wetness + elapsed * rate))

        # game.weather can also be set by story consequences (change_weather)
        if self.game.weather != self._kind:
            self._start(self.game.weather, now)
        elif now >= self._next_change:
            kinds, weights = NEXT_WEATHER.get(self._kind, NEXT_WEATHER["clear"])
            kind = self.rng.choices(kinds, weights)[0]
            self._start(kind, now)
            self._announce(WEATHER_MESSAGES[kind])

    def _update_lightning(self, dt):
        if self._flash_age is not None:
            self._flash_age += dt
            if self._flash_age > 0.65:
                self._flash_age = None

        if self._thunder_in is not None:
            self._thunder_in -= dt
            if self._thunder_in <= 0:
                self._thunder_in = None
                self._announce("Thunder rolls across the sky.")

        if self.game.weather != "storm" or not self.is_outdoors:
            return
        self._strike_in -= dt
        if self._strike_in <= 0:
            self._strike_in = self._fx.uniform(7.0, 20.0)
            self._flash_age = 0.0
            if self._fx.random() < 0.4:
                self._thunder_in = self._fx.uniform(0.5, 2.5)

    def _flash_alpha(self):
        age = self._flash_age
        if age is None or not self.lightning_flashes:
            return 0
        if age < 0.08:
            return 100
        if age < 0.16:
            return 20
        if age < 0.25:
            return 75
        return max(0, int(75 * (1 - (age - 0.25) / 0.4)))

    def sky_tint(self):
        return _scaled_tint(OVERCAST_TINT, self.intensity, 8)

    def wet_tint(self):
        return _scaled_tint(WET_TINT, self.wetness, 4)

    def is_exposed(self, tile):
        return getattr(tile, "name", "") not in SHELTER_TILE_NAMES and not is_water_tile(tile)

    def apply_wetness(self, tile, color_tint):
        if not self.is_outdoors or not self.is_exposed(tile):
            return color_tint
        return combine_tints(color_tint, self.wet_tint())

    def draw_puddle(self, surface, draw_x, draw_y, x, y, tile):
        level = round(self.wetness * 4)
        if level < 2 or not self.is_outdoors or getattr(tile, "blocked", False) or not self.is_exposed(tile):
            return
        world_x, world_y = chunk_local_to_world_position(self.game.overworld_chunk_coord, (x, y))
        seed = (world_x * 73856093) ^ (world_y * 19349663)
        if seed % 100 >= PUDDLE_CHANCE:
            return
        surface.blit(self._puddle(seed // 100 % 4, level), (int(draw_x), int(draw_y)))

    def _puddle(self, variant, level):
        size = config.TILE_SIZE
        key = (variant, level, size)
        if key not in self._puddles:
            rng = random.Random(variant)
            puddle = pygame.Surface((size, size), pygame.SRCALPHA)
            width = int(size * rng.uniform(0.45, 0.75))
            height = max(2, int(width * rng.uniform(0.35, 0.55)))
            left = rng.randint(0, size - width)
            top = rng.randint(size // 3, size - height)
            pygame.draw.ellipse(puddle, (60, 80, 112, 18 * level), (left, top, width, height))
            pygame.draw.line(puddle, (170, 190, 220, 16 * level),
                             (left + width // 4, top + height // 3),
                             (left + width // 2, top + height // 3))
            self._puddles[key] = puddle
        return self._puddles[key]

    def _new_drop(self, width, height):
        return [
            self._fx.uniform(0, width),
            self._fx.uniform(-height, height),
            self._fx.uniform(6, 16),
            self._fx.uniform(420, 720),
            self._fx.randint(60, 150),
            2 if self._fx.random() < 0.15 else 1,
        ]

    def _prepare_layer(self, size):
        if self._layer is None or self._layer.get_size() != size:
            width, height = size
            self._layer = pygame.Surface(size, pygame.SRCALPHA)
            count = int(width * height * MAX_DROPS_PER_PIXEL)
            self._drops = [self._new_drop(width, height) for _ in range(count)]

    def draw(self, surface, camera, game_map):
        if not self.is_outdoors:
            return
        flash = self._flash_alpha()
        if self.intensity <= 0 and not flash:
            return

        self._prepare_layer(surface.get_size())
        width, height = surface.get_size()
        offset_x, offset_y = camera.world_to_screen(0, 0)
        dt = self._dt
        self._layer.fill((0, 0, 0, 0))

        for drop in self._drops[:int(len(self._drops) * self.intensity)]:
            x, y, length, speed, alpha, thickness = drop
            x = (x + self.wind * dt) % width
            y += speed * dt
            if y > height:
                y = self._fx.uniform(-40, 0)
                x = self._fx.uniform(0, width)
            drop[0], drop[1] = x, y

            tile_x = int(x / config.TILE_SIZE - offset_x)
            tile_y = int(y / config.TILE_SIZE - offset_y)
            if 0 <= tile_x < game_map.width and 0 <= tile_y < game_map.height:
                if getattr(game_map.tiles[tile_y][tile_x], "name", "") in SHELTER_TILE_NAMES:
                    continue

            scale = length / math.hypot(self.wind, speed)
            tail = (x - self.wind * scale, y - speed * scale)
            pygame.draw.line(self._layer, (170, 190, 225, alpha), tail, (x, y), thickness)

        surface.blit(self._layer, (0, 0))

        if flash:
            self._layer.fill((205, 215, 255, flash))
            surface.blit(self._layer, (0, 0))