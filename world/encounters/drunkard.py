import random

from world import tile
from items.items import Chest, generate_random_loot

_DIRECTIONS = ((1, 0), (-1, 0), (0, 1), (0, -1))
_CAVE_BORDER_DIRECTIONS = tuple(
    (dx, dy)
    for dy in (-1, 0, 1)
    for dx in (-1, 0, 1)
    if dx or dy
)


def _distance(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _in_bounds(game_map, x, y):
    return 0 < x < game_map.width - 1 and 0 < y < game_map.height - 1


def _is_solid(game_map, center, radius, forbidden):
    center_x, center_y = center
    return all(
        game_map.tiles[y][x] is tile.wall and (x, y) not in forbidden
        for x in range(center_x - radius, center_x + radius + 1)
        for y in range(center_y - radius, center_y + radius + 1)
    )


def _can_carve(game_map, x, y, anchors, forbidden):
    if not _in_bounds(game_map, x, y) or (x, y) in forbidden or game_map.tiles[y][x] is not tile.wall:
        return False
    return all(
        game_map.tiles[y + dy][x + dx].blocked or (x + dx, y + dy) in anchors
        for dx, dy in _DIRECTIONS
    )


def _step_toward(x, y, target, bias):
    if random.random() < bias:
        options = []
        if target[0] != x:
            options.append((1 if target[0] > x else -1, 0))
        if target[1] != y:
            options.append((0, 1 if target[1] > y else -1))
        if options:
            return random.choice(options)
    return random.choice(_DIRECTIONS)


def _walk_corridor(game_map, start, target, anchors, forbidden, max_steps=80, bias=0.6):
    x, y = start
    path = [start]
    for _ in range(max_steps):
        if any((x + dx, y + dy) in anchors for dx, dy in _DIRECTIONS):
            return path
        dx, dy = _step_toward(x, y, target, bias)
        if _can_carve(game_map, x + dx, y + dy, anchors, forbidden):
            x, y = x + dx, y + dy
            path.append((x, y))
    return None


def connect_rooms_drunkard(game_map, room_a, room_b, max_tunnel_length=None, bias=0.7):
    start, target = room_a.center(), room_b.center()
    if max_tunnel_length is not None and _distance(start, target) > max_tunnel_length:
        return None

    x, y = start
    path = [start]
    for _ in range(_distance(start, target) * 4):
        if (x, y) == target:
            break
        dx, dy = _step_toward(x, y, target, bias)
        if _in_bounds(game_map, x + dx, y + dy):
            x, y = x + dx, y + dy
            path.append((x, y))
    while x != target[0]:
        x += 1 if target[0] > x else -1
        path.append((x, y))
    while y != target[1]:
        y += 1 if target[1] > y else -1
        path.append((x, y))

    for x, y in path:
        if game_map.tiles[y][x].blocked:
            game_map.tiles[y][x] = tile.floor
    return path[len(path) // 2]


def _walk_chamber(center, radius, size):
    center_x, center_y = x, y = center
    cells = {center}
    while len(cells) < size:
        dx, dy = random.choice(_DIRECTIONS)
        x = max(center_x - radius, min(x + dx, center_x + radius))
        y = max(center_y - radius, min(y + dy, center_y + radius))
        cells.add((x, y))
    return cells


def generate_drunkard_room(center, radius, size):
    """Return a compact, irregular chamber carved by a drunkard's walk."""
    return _walk_chamber(center, radius, size)


def generate_drunkard_warrens(game_map, level_number, reachable, forbidden, props, count,
                              prop_chance=0.15, chest_chance=0.35):
    anchors = {(x, y) for x, y in reachable if _in_bounds(game_map, x, y) and (x, y) not in forbidden}
    decor = [prop for prop in props if not prop.blocked]
    placed = 0

    for _ in range(count * 60):
        if placed >= count or not anchors:
            break

        radius = random.randint(2, 3)
        margin = radius + 2
        if game_map.width <= margin * 2 or game_map.height <= margin * 2:
            break
        center = (random.randrange(margin, game_map.width - margin),
                  random.randrange(margin, game_map.height - margin))
        if not _is_solid(game_map, center, radius + 1, forbidden):
            continue

        target = min(anchors, key=lambda pos: (_distance(pos, center), pos))
        if _distance(target, center) > 18:
            continue

        path = _walk_corridor(game_map, center, target, anchors, forbidden)
        if path is None:
            continue

        chamber = _walk_chamber(center, radius, radius * radius * 2)
        carved = chamber | set(path)
        for x, y in carved:
            for dx, dy in _CAVE_BORDER_DIRECTIONS:
                wx, wy = x + dx, y + dy
                if _in_bounds(game_map, wx, wy) and game_map.tiles[wy][wx] is tile.wall:
                    game_map.tiles[wy][wx] = tile.cave_wall
        for x, y in carved:
            game_map.tiles[y][x] = tile.cave_floor

        for x, y in sorted(chamber):
            if decor and random.random() < prop_chance:
                game_map.tiles[y][x] = random.choice(decor)

        spots = sorted(chamber - set(path))
        if spots and random.random() < chest_chance:
            x, y = max(spots, key=lambda pos: _distance(pos, path[-1]))
            game_map.tiles[y][x] = tile.cave_floor
            game_map.items_on_ground.append(Chest(x, y, contents=generate_random_loot(level_number)))

        anchors |= carved
        placed += 1

    return placed
