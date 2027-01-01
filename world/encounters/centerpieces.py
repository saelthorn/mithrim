import math
import random
from collections import deque

from world import tile
from world.encounters.church import _is_open_floor, _place_decor
from world.water_features import lake
from items.items import CampfireKit


def cross_shape(cx, cy):
    tiles = {(x, y) for y in range(cy - 9, cy + 10) for x in range(cx - 3, cx + 4)}
    tiles |= {(x, y) for y in range(cy - 3, cy + 4) for x in range(cx - 9, cx + 10)}
    return tiles


def cave_shape(cx, cy):
    phase_a, phase_b, phase_c = (random.uniform(0, math.tau) for _ in range(3))
    tiles = set()
    for dy in range(-9, 10):
        for dx in range(-11, 12):
            if dx * dx + dy * dy <= 9:
                tiles.add((cx + dx, cy + dy))
                continue
            angle = math.atan2(dy / 0.75, dx)
            wobble = 1 + 0.12 * math.sin(3 * angle + phase_a) + 0.08 * math.sin(5 * angle + phase_b) + 0.05 * math.sin(2 * angle + phase_c)
            if (dx / 8.5) ** 2 + (dy / 6.5) ** 2 <= wobble ** 2:
                tiles.add((cx + dx, cy + dy))
    return tiles


def comb_hall_shape(cx, cy):
    tiles = {(x, y) for y in range(cy - 11, cy + 12) for x in range(cx - 4, cx + 5)}
    for y in range(cy - 9, cy + 10, 3):
        for dx in (5, 6):
            tiles |= {(cx - dx, y), (cx + dx, y)}
    return tiles


def web_shape(cx, cy):
    tiles = set()
    for dy in range(-9, 10):
        for dx in range(-9, 10):
            dist = math.hypot(dx, dy)
            if dist > 9.4:
                continue
            spoke = abs(dx) <= 1 or abs(dy) <= 1 or abs(abs(dx) - abs(dy)) <= 1
            ring = abs(dist - 4.5) <= 1.0 or abs(dist - 8.5) <= 0.9
            if dist <= 2.6 or ring or (spoke and dist <= 9):
                tiles.add((cx + dx, cy + dy))
    return tiles


def octagon_shape(cx, cy):
    return {
        (cx + dx, cy + dy)
        for dy in range(-8, 9) for dx in range(-8, 9)
        if abs(dx) + abs(dy) <= 12
    }


def square_shape(cx, cy):
    return {(x, y) for y in range(cy - 7, cy + 8) for x in range(cx - 7, cx + 8)}


def t_hall_shape(cx, cy):
    tiles = {(x, y) for y in range(cy - 4, cy + 3) for x in range(cx - 10, cx + 11)}
    tiles |= {(x, y) for y in range(cy + 3, cy + 10) for x in range(cx - 3, cx + 4)}
    return tiles


def _reachable(game_map, start, bounds):
    x1, y1, x2, y2 = bounds
    seen, queue = {start}, deque([start])
    while queue:
        x, y = queue.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nxt = (x + dx, y + dy)
            if nxt in seen or not (x1 <= nxt[0] <= x2 and y1 <= nxt[1] <= y2):
                continue
            if game_map.is_walkable(*nxt):
                seen.add(nxt)
                queue.append(nxt)
    return seen


def _block(game_map, hub, x, y, blocker, stairs_positions):
    center_x, center_y = hub.center()
    if (x, y) in {(center_x + dx, center_y + dy) for dx in (0, 1) for dy in (0, 1)}:
        return False
    if not hub.contains(x, y) or not _is_open_floor(game_map, x, y, stairs_positions):
        return False

    bounds = (hub.x1 - 6, hub.y1 - 6, hub.x2 + 6, hub.y2 + 6)
    before = _reachable(game_map, hub.center(), bounds)
    previous = game_map.tiles[y][x]
    game_map.tiles[y][x] = blocker
    if before - {(x, y)} != _reachable(game_map, hub.center(), bounds):
        game_map.tiles[y][x] = previous
        return False
    return True


def _decor(game_map, hub, x, y, decor, stairs_positions):
    if hub.contains(x, y):
        _place_decor(game_map, x, y, decor, stairs_positions)


def _place_item(game_map, hub, x, y, template, stairs_positions):
    if not hub.contains(x, y) or not _is_open_floor(game_map, x, y, stairs_positions):
        return False
    if any(item.x == x and item.y == y for item in game_map.items_on_ground):
        return False

    from items.items import claim_unique_item

    item = claim_unique_item(template)
    if item is None:
        return False
    item.x, item.y = x, y
    game_map.items_on_ground.append(item)
    return True


def _scatter(game_map, hub, choices, chance, stairs_positions, min_dist=0, max_dist=99):
    center_x, center_y = hub.center()
    for x, y in hub.inner_tiles():
        if min_dist <= math.hypot(x - center_x, y - center_y) <= max_dist and random.random() < chance:
            _decor(game_map, hub, x, y, random.choice(choices), stairs_positions)


def _stockpile(game_map, hub, stairs_positions, count, excluded=()):
    choices = (tile.crate, tile.barrel, tile.dungeon_two_crates, tile.dungeon_three_barrels)
    edges = [position for position in hub.edge_tiles() if position not in excluded]
    random.shuffle(edges)
    placed = 0
    for x, y in edges:
        if _block(game_map, hub, x, y, random.choice(choices), stairs_positions):
            placed += 1
            if placed == count:
                break


def dress_cathedral(game_map, hub, stairs_positions, is_final):
    cx, cy = hub.center()
    _decor(game_map, hub, cx, cy, tile.dungeon_ritual_circle, stairs_positions)
    _block(game_map, hub, cx, cy - 8, tile.altar, stairs_positions)
    for dx in (-2, 2):
        _block(game_map, hub, cx + dx, cy - 8, tile.dungeon_banner, stairs_positions)
    for y in (cy - 7, cy - 5, cy + 5, cy + 7):
        for dx in (-2, 2):
            _block(game_map, hub, cx + dx, y, tile.dungeon_pillar, stairs_positions)
    for x in (cx - 7, cx - 5, cx + 5, cx + 7):
        for dy in (-2, 2):
            _block(game_map, hub, x, cy + dy, tile.dungeon_pillar, stairs_positions)
    for y in (cy + 4, cy + 6, cy + 8):
        for dx in (-3, -2, 2, 3):
            if random.random() < 0.85:
                _decor(game_map, hub, cx + dx, y, random.choice((tile.rubble, tile.rubble, tile.bones)), stairs_positions)
    for dx in (-8, 8):
        for dy in (-2, 2):
            _block(game_map, hub, cx + dx, cy + dy, tile.dungeon_banner, stairs_positions)
        _block(game_map, hub, cx + dx, cy, tile.torch, stairs_positions)
    _block(game_map, hub, cx, cy + 8, tile.torch, stairs_positions)
    _stockpile(game_map, hub, stairs_positions, 4)
    if is_final:
        for dx, dy in ((3, 0), (-3, 0), (0, 3), (0, -3)):
            _decor(game_map, hub, cx + dx, cy + dy, tile.dungeon_ritual_circle, stairs_positions)


def dress_cavern(game_map, hub, stairs_positions, is_final):
    cx, cy = hub.center()
    _place_item(game_map, hub, cx, cy, CampfireKit(), stairs_positions)
    spots = [(-5, -3), (5, -3), (-5, 3), (5, 3), (0, -5), (0, 5)]
    random.shuffle(spots)
    for dx, dy in spots[:4]:
        _block(game_map, hub, cx + dx, cy + dy, tile.cave_tent, stairs_positions)
    _block(game_map, hub, cx + 2, cy - 1, tile.cave_cauldron, stairs_positions)
    for dx in (-2, 2):
        _block(game_map, hub, cx + dx, cy - 5, tile.cave_shelf_one, stairs_positions)
        _block(game_map, hub, cx + dx, cy + 5, tile.cave_bed, stairs_positions)

    _stockpile(game_map, hub, stairs_positions, 8)
    _scatter(game_map, hub, (tile.cave_bones, tile.cave_bones, tile.cave_fresh_bones, tile.cave_rubble, tile.cave_mushroom), 0.2, stairs_positions, 3, 9)
    if is_final:
        for dx in (-6, 6):
            _block(game_map, hub, cx + dx, cy, tile.cave_banner, stairs_positions)


def dress_hall_of_kings(game_map, hub, stairs_positions, is_final):
    cx, cy = hub.center()
    for y in (cy - 7, cy - 4, cy - 1, cy + 2, cy + 5, cy + 8):
        for dx in (-3, 3):
            _block(game_map, hub, cx + dx, y, tile.dungeon_pillar, stairs_positions)
    for y in range(cy - 9, cy + 10, 3):
        for dx in (5, 6):
            for side in (-1, 1):
                if random.random() < 0.7:
                    _decor(game_map, hub, cx + side * dx, y, random.choice((tile.bones, tile.bones, tile.fresh_bones)), stairs_positions)
    if is_final:
        _block(game_map, hub, cx, cy - 10, tile.altar, stairs_positions)
    else:
        _decor(game_map, hub, cx, cy - 10, tile.rubble, stairs_positions)
    for dx in (-2, 2):
        _block(game_map, hub, cx + dx, cy - 10, tile.torch, stairs_positions)
    for y in (cy - 9, cy - 3, cy + 3, cy + 9):
        for dx in (-6, 6):
            _block(game_map, hub, cx + dx, y, tile.dungeon_banner, stairs_positions)
    if is_final:
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
            _decor(game_map, hub, cx + dx, cy + dy, tile.dungeon_ritual_circle, stairs_positions)
    _stockpile(game_map, hub, stairs_positions, 6)


def dress_web_hall(game_map, hub, stairs_positions, is_final):
    cx, cy = hub.center()
    _scatter(game_map, hub, (tile.fresh_bones, tile.fresh_bones, tile.bones, tile.mushroom, tile.mushroom), 0.24, stairs_positions, 3, 9)
    for dx, dy in ((-2, -2), (2, -2), (-2, 2), (2, 2)):
        _block(game_map, hub, cx + dx, cy + dy, tile.cob_web, stairs_positions)
    web_tiles = [(x, y) for x, y in hub.inner_tiles() if 3 <= math.hypot(x - cx, y - cy) <= 9]
    random.shuffle(web_tiles)
    for x, y in web_tiles[:20 if is_final else 16]:
        _block(game_map, hub, x, y, tile.cob_web, stairs_positions)
    _stockpile(game_map, hub, stairs_positions, 4)


def dress_arena(game_map, hub, stairs_positions, is_final):
    cx, cy = hub.center()
    for dx, dy in ((5, 5), (-5, 5), (5, -5), (-5, -5)):
        _block(game_map, hub, cx + dx, cy + dy, tile.dungeon_pillar, stairs_positions)
    for dx, dy in ((0, -8), (0, 8), (-8, 0), (8, 0)):
        _block(game_map, hub, cx + dx, cy + dy, tile.dungeon_banner, stairs_positions)
    _block(game_map, hub, cx - 3, cy - 7, tile.forge, stairs_positions)
    _block(game_map, hub, cx + 3, cy - 7, tile.anvil, stairs_positions)
    _block(game_map, hub, cx - 5, cy - 7, tile.dungeon_shelf_one, stairs_positions)
    _block(game_map, hub, cx + 5, cy - 7, tile.dungeon_shelf_two, stairs_positions)
    for dx, dy in ((-7, 0), (7, 0), (0, -7), (0, 7)):
        _block(game_map, hub, cx + dx, cy + dy, tile.dungeon_barricade, stairs_positions)
    _scatter(game_map, hub, (tile.bones, tile.fresh_bones, tile.rubble), 0.34, stairs_positions, 3, 4.5)
    if is_final:
        for dx, dy in ((6, 3), (-6, 3), (6, -3), (-6, -3)):
            _block(game_map, hub, cx + dx, cy + dy, random.choice((tile.crate, tile.barrel)), stairs_positions)
    _stockpile(game_map, hub, stairs_positions, 6)


def dress_atrium(game_map, hub, stairs_positions, is_final):
    cx, cy = hub.center()
    for dx in range(-5, 6):
        for dy in range(-5, 6):
            if abs(dx) >= 2 and abs(dy) >= 2 and (cx + dx, cy + dy) not in stairs_positions.values():
                game_map.tiles[cy + dy][cx + dx] = lake
    for dx, dy in ((6, 6), (-6, 6), (6, -6), (-6, -6)):
        _block(game_map, hub, cx + dx, cy + dy, tile.dungeon_pillar, stairs_positions)
    _block(game_map, hub, cx, cy - 6, tile.altar, stairs_positions)
    for dx, dy in ((-7, 0), (7, 0), (0, -7), (0, 7)):
        _block(game_map, hub, cx + dx, cy + dy, tile.dungeon_banner, stairs_positions)
    for dx, dy in ((-6, 0), (6, 0), (0, 6)):
        _decor(game_map, hub, cx + dx, cy + dy, tile.dungeon_grass, stairs_positions)
    _scatter(game_map, hub, (tile.dungeon_grass, tile.dungeon_grass_two, tile.rubble, tile.mushroom, tile.mushroom), 0.16, stairs_positions)
    _stockpile(game_map, hub, stairs_positions, 6)


def dress_feast_hall(game_map, hub, stairs_positions, is_final):
    from items.items import iron_short_sword, meat

    cx, cy = hub.center()
    _scatter(game_map, hub, (tile.bones, tile.rubble, tile.rubble), 0.14, stairs_positions, 4)

    for x in range(cx - 6, cx + 7):
        _block(game_map, hub, x, cy - 2, tile.dungeon_table, stairs_positions)
        if x % 2 == 0:
            _decor(game_map, hub, x, cy - 3, tile.dungeon_chair, stairs_positions)
            _decor(game_map, hub, x, cy - 1, tile.dungeon_chair, stairs_positions)

    for dungeon_table_range in (range(cx - 8, cx - 3), range(cx + 4, cx + 9)):
        for x in dungeon_table_range:
            _block(game_map, hub, x, cy + 1, tile.dungeon_table, stairs_positions)
    for seat_range in (range(cx - 7, cx - 3, 2), range(cx + 5, cx + 9, 2)):
        for x in seat_range:
            for y in (cy, cy + 2):
                _decor(game_map, hub, x, y, tile.dungeon_chair, stairs_positions)

    for dx in (-5, 5):
        _block(game_map, hub, cx + dx, cy - 4, tile.fireplace, stairs_positions)

    for dx in (-9, 9):
        for y in (cy - 2, cy + 1):
            _block(game_map, hub, cx + dx, y, tile.dungeon_banner, stairs_positions)
    for dx in (-3, 3):
        _block(game_map, hub, cx + dx, cy + 7, tile.dungeon_banner, stairs_positions)

    meat_positions = ((cx - 3, cy + 2), (cx + 3, cy + 2))
    sword_positions = ((cx - 2, cy + 6), (cx + 2, cy + 6))
    item_positions = set(meat_positions + sword_positions)
    _stockpile(game_map, hub, stairs_positions, 16, item_positions)

    for x, y in meat_positions:
        _place_item(game_map, hub, x, y, meat, stairs_positions)
    for x, y in sword_positions:
        _place_item(game_map, hub, x, y, iron_short_sword, stairs_positions)

    if is_final:
        for dx in (-9, 9):
            _block(game_map, hub, cx + dx, cy - 3, tile.dungeon_banner, stairs_positions)


CENTERPIECES = {
    "cathedral": (cross_shape, dress_cathedral),
    "cavern": (cave_shape, dress_cavern),
    "hall_of_kings": (comb_hall_shape, dress_hall_of_kings),
    "web_hall": (web_shape, dress_web_hall),
    "arena": (octagon_shape, dress_arena),
    "atrium": (square_shape, dress_atrium),
    "feast_hall": (t_hall_shape, dress_feast_hall),
}
