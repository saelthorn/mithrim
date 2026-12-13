import random

from world import tile
from world.encounters.church import _place_blocker, _place_decor

_STASH = (tile.crate, tile.barrel)
_VAULT_STASH = ((4, 0), (-4, 0), (0, 4), (0, -4), (4, 2), (-4, -2))
_LOOT_LITTER = (tile.bones, tile.rubble, tile.rubble)


def generate_bandit_den(game_map, room, stairs_positions):
    center_x, center_y = room.center()
    table_placed = _place_blocker(game_map, room, center_x, center_y, tile.table, stairs_positions)
    if table_placed:
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            _place_decor(game_map, center_x + dx, center_y + dy, tile.chair, stairs_positions)

    for corner_x in (room.x1 + 1, room.x2 - 1):
        for corner_y in (room.y1 + 1, room.y2 - 1):
            _place_blocker(game_map, room, corner_x, corner_y, random.choice(_STASH), stairs_positions)
    return bool(table_placed)


def generate_bandit_vault(game_map, room, stairs_positions):
    center_x, center_y = room.center()
    inner = set(room.inner_tiles())
    if (center_x, center_y) not in inner:
        return False

    stashes_placed = 0
    for index, (dx, dy) in enumerate(_VAULT_STASH):
        if (center_x + dx, center_y + dy) in inner:
            stashes_placed += _place_blocker(
                game_map, room, center_x + dx, center_y + dy, _STASH[index % 2], stairs_positions
            )

    if (center_x, center_y - 3) in inner and _place_blocker(game_map, room, center_x, center_y - 3, tile.table, stairs_positions):
        for dx in (-1, 1):
            _place_decor(game_map, center_x + dx, center_y - 3, tile.chair, stairs_positions)

    for dx in range(-3, 4):
        for dy in range(-3, 4):
            if (center_x + dx, center_y + dy) in inner and random.random() < 0.15:
                _place_decor(game_map, center_x + dx, center_y + dy, random.choice(_LOOT_LITTER), stairs_positions)
    return stashes_placed > 0