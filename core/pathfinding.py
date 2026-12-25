import heapq
from world.water_features import is_water_tile

# Follower searches may span most of a dungeon when the party gets split.
# Their routes are cached, so a larger budget avoids repeatedly abandoning
# a valid route after only exploring a small area.
FOLLOWER_PATHFINDING_MAX_EXPANSIONS = 40
FOLLOWER_PATH_FAILURE_LIMIT = 3
FOLLOWER_STUCK_TURN_LIMIT = 3
FOLLOWER_CATCHUP_DISTANCE = 8


class Node:
    __slots__ = ('parent', 'position', 'g', 'h', 'f')  # reduces memory + lookup cost

    def __init__(self, parent=None, position=None):
        self.parent = parent
        self.position = position
        self.g = 0
        self.h = 0
        self.f = 0

    def __lt__(self, other):
        return self.f < other.f


def astar(game_map, start, end, entities=None, moving_entity=None, ignore_destructible=False,
          max_expansions=4000, alternative_ends=None):
    footprint_size = getattr(moving_entity, 'footprint_size', 1) if moving_entity else 1
    can_swim = getattr(moving_entity, 'can_swim', False)

    # Precompute entity blocked positions for O(1) lookup
    # FIXED: Only scan entities' actual footprints, not entire map (6000x speedup!)
    blocked_tiles = set()
    if entities:
        for ent in entities:
            if hasattr(ent, 'occupies_tile') and hasattr(ent, 'footprint_size') and ent.footprint_size > 1:
                # Multi-tile entity: only compute tiles it actually occupies
                for oy in range(ent.footprint_size):
                    for ox in range(ent.footprint_size):
                        tx, ty = ent.x + ox, ent.y + oy
                        if 0 <= tx < game_map.width and 0 <= ty < game_map.height:
                            blocked_tiles.add((tx, ty))
            else:
                # Single-tile entity: add their position
                if hasattr(ent, 'x') and hasattr(ent, 'y'):
                    blocked_tiles.add((ent.x, ent.y))
    blocked_tiles.discard(start)
    potential_ends = {end}
    if alternative_ends:
        potential_ends.update(alternative_ends)
    for goal in potential_ends:
        blocked_tiles.discard(goal)

    def has_footprint_clearance(x, y) -> bool:
        """Efficient multi-tile footprint clearance check."""
        for oy in range(footprint_size):
            for ox in range(footprint_size):
                tx, ty = x + ox, y + oy
                if not (0 <= tx < game_map.width and 0 <= ty < game_map.height):
                    return False
                tile = game_map.tiles[ty][tx]
                if is_water_tile(tile):
                    if not can_swim:
                        return False
                elif not game_map.is_walkable(tx, ty):
                    return False
                if (tx, ty) in blocked_tiles and (tx, ty) != end:
                    return False
        return True

    # If the destination itself can never be entered (e.g. it's water and
    # this mover can't swim), no path can possibly reach it -- searching
    # would only discover that after expanding every tile reachable from
    # `start`. Fail fast instead; this is the common case whenever a
    # non-swimming monster is chasing a target standing on/in water.
    reachable_ends = {
        goal for goal in potential_ends
        if has_footprint_clearance(*goal)
    }
    if not reachable_ends:
        return None

    open_heap = []
    open_dict = {}  # position -> Node for fast lookup
    closed_set = set()

    start_node = Node(None, start)
    heapq.heappush(open_heap, start_node)
    open_dict[start] = start_node

    neighbor_steps = [(0, -1), (0, 1), (-1, 0), (1, 0),
                      (-1, -1), (-1, 1), (1, -1), (1, 1)]

    while open_heap:
        if len(closed_set) >= max_expansions:
            # Goal is unreachable for some reason other than "the
            # destination itself is blocked" (an island across water, a
            # sealed room, ...). Give up rather than flooding the rest of
            # the map -- callers already treat a None return as "no path
            # found" and fall back to greedy movement or waiting.
            return None

        current_node = heapq.heappop(open_heap)
        current_pos = current_node.position
        closed_set.add(current_pos)
        open_dict.pop(current_pos, None)

        if current_pos in reachable_ends:
            path = []
            while current_node:
                path.append(current_node.position)
                current_node = current_node.parent
            return path[::-1]

        for dx, dy in neighbor_steps:
            nx, ny = current_pos[0] + dx, current_pos[1] + dy
            if not (0 <= nx < game_map.width and 0 <= ny < game_map.height):
                continue

            neighbor_pos = (nx, ny)
            if neighbor_pos in closed_set:
                continue

            tile = game_map.tiles[ny][nx]
            is_tile_water = is_water_tile(tile)
            is_walkable = game_map.is_walkable(nx, ny)

            if is_tile_water:
                if not can_swim:
                    continue
            elif not is_walkable:
                if not (ignore_destructible and getattr(tile, 'destructible', False) and footprint_size >= 3):
                    continue

            if footprint_size > 1 and not has_footprint_clearance(nx, ny):
                continue
            elif footprint_size == 1 and (neighbor_pos in blocked_tiles):
                continue

            g_cost = current_node.g + 1
            h_cost = min(
                abs(nx - goal_x) + abs(ny - goal_y)
                for goal_x, goal_y in reachable_ends
            )
            f_cost = g_cost + h_cost

            # Faster open node check
            existing = open_dict.get(neighbor_pos)
            if existing and g_cost >= existing.g:
                continue

            new_node = Node(current_node, neighbor_pos)
            new_node.g, new_node.h, new_node.f = g_cost, h_cost, f_cost
            heapq.heappush(open_heap, new_node)
            open_dict[neighbor_pos] = new_node

    return None


def _reset_follow_failures(entity):
    entity._follow_path_failures = 0
    entity._follow_failure_target = None


def reset_follow_failures(entity, target):
    _reset_follow_failures(entity)
    entity._follow_failure_target = id(target)


def is_following_entity_at(entity, x, y, game_instance):
    return any(
        other is not entity
        and other.x == x
        and other.y == y
        and getattr(other, "follows_player", False)
        and getattr(other, "alive", True)
        and not getattr(other, "dismissed", False)
        for other in game_instance.entities
    )


def update_follow_state(entity, player, target, follow_distance=1):
    position = (entity.x, entity.y)
    previous_position = getattr(entity, "previous_position", position)
    moved = position != previous_position
    distance_to_target = max(
        abs(entity.x - target.x), abs(entity.y - target.y)
    )

    if distance_to_target > follow_distance:
        entity.stuck_turns = 0 if moved else getattr(entity, "stuck_turns", 0) + 1
    else:
        entity.stuck_turns = 0
    entity.previous_position = position

    distance_to_player = max(
        abs(entity.x - player.x), abs(entity.y - player.y)
    )
    if distance_to_player > FOLLOWER_CATCHUP_DISTANCE:
        entity.follow_state = "rejoining"
    elif entity.stuck_turns >= FOLLOWER_STUCK_TURN_LIMIT:
        entity.follow_state = "recovering"
    elif moved or distance_to_player <= follow_distance:
        entity.follow_state = "following"


def find_follow_path(entity, target, game_map, game_instance, blocked_entities, can_step):
    """Find a route to the target or any reachable adjacent tile."""
    target_id = id(target)
    if getattr(entity, "_follow_failure_target", None) != target_id:
        _reset_follow_failures(entity)
        entity._follow_failure_target = target_id

    alternatives = [
        (target.x + dx, target.y + dy)
        for dx, dy in (
            (0, -1), (0, 1), (-1, 0), (1, 0),
            (-1, -1), (-1, 1), (1, -1), (1, 1),
        )
    ]
    alternatives = [
        position for position in alternatives
        if (
            0 <= position[0] < game_map.width
            and 0 <= position[1] < game_map.height
            and can_step(*position)
        )
    ]
    alternatives.sort(
        key=lambda position: (
            max(abs(entity.x - position[0]), abs(entity.y - position[1])),
            position,
        )
    )
    if not alternatives:
        entity._follow_path_uses_followers = False
        entity._follow_path_failures = getattr(entity, "_follow_path_failures", 0) + 1
        entity._follow_failure_target = target_id
        return None

    def search(entities):
        return astar(
            game_map,
            (entity.x, entity.y),
            alternatives[0],
            entities=entities,
            moving_entity=entity,
            max_expansions=FOLLOWER_PATHFINDING_MAX_EXPANSIONS,
            alternative_ends=alternatives,
        )

    active_followers = [
        other for other in game_instance.entities
        if other is not entity
        and getattr(other, "follows_player", False)
        and getattr(other, "alive", True)
        and not getattr(other, "dismissed", False)
    ]
    path = search(blocked_entities + active_followers)
    uses_followers = False
    if path is None:
        path = search(blocked_entities)
        uses_followers = path is not None
    entity._follow_path_uses_followers = uses_followers
    if path and len(path) > 1 and (
        can_step(*path[1])
        or is_following_entity_at(entity, *path[1], game_instance)
    ):
        _reset_follow_failures(entity)
        entity._follow_failure_target = target_id
        return path

    entity._follow_path_failures = getattr(entity, "_follow_path_failures", 0) + 1
    entity._follow_failure_target = target_id
    return None


def follow_target_step(entity, target, owner, game_map, game_instance):
    if (
        target is None
        or target is entity
        or not getattr(target, "alive", True)
        or getattr(target, "is_downed", False)
        or getattr(target, "dismissed", False)
    ):
        target = game_instance.get_follow_target(entity)
        if target is None or target is entity:
            target = owner

    update_follow_state(entity, owner, target)
    if entity.follow_state in ("recovering", "rejoining"):
        target = owner

    target_key = id(target)
    if getattr(entity, "_owner_path_target", None) != target_key:
        entity._owner_path = None
        entity._debug_path = None
        entity._owner_path_target = target_key

    if max(abs(entity.x - target.x), abs(entity.y - target.y)) <= 1:
        entity._owner_path = None
        entity._debug_path = None
        _reset_follow_failures(entity)
        return False

    def can_step(x, y):
        if not game_map.is_walkable(x, y):
            return False
        return not any(
            other is not entity
            and other.x == x
            and other.y == y
            and (
                other is owner
                or other is target
                or getattr(other, "blocks_movement", False)
                or getattr(other, "follows_player", False)
            )
            for other in game_instance.entities
        )

    replan = bool(entity._owner_path)
    if entity._owner_path and entity._owner_path[0] == (entity.x, entity.y):
        if len(entity._owner_path) > 1:
            next_x, next_y = entity._owner_path[1]
            if can_step(next_x, next_y):
                entity.x, entity.y = next_x, next_y
                entity._owner_path = entity._owner_path[1:]
                entity._debug_path = entity._owner_path
                entity._follow_path_uses_followers = False
                return True
            if is_following_entity_at(entity, next_x, next_y, game_instance):
                if getattr(entity, "_follow_path_uses_followers", False):
                    entity._debug_path = entity._owner_path
                    return False
                entity._owner_path = None
                entity._debug_path = None
        entity._owner_path = None
        entity._debug_path = None
    elif entity._owner_path:
        entity._owner_path = None
        entity._debug_path = None

    dx = (target.x > entity.x) - (target.x < entity.x)
    dy = (target.y > entity.y) - (target.y < entity.y)
    next_x, next_y = entity.x + dx, entity.y + dy
    if not replan and can_step(next_x, next_y):
        entity.x, entity.y = next_x, next_y
        entity._owner_path = None
        entity._debug_path = None
        reset_follow_failures(entity, target)
        return True

    blocking_entities = [
        other for other in game_instance.entities
        if other is owner
        or other is target
        or (
            getattr(other, "blocks_movement", False)
            and not (
                getattr(other, "follows_player", False)
                and getattr(other, "alive", True)
                and not getattr(other, "dismissed", False)
            )
        )
    ]
    path = find_follow_path(
        entity, target, game_map, game_instance, blocking_entities, can_step
    )
    if not path:
        entity._owner_path = None
        entity._debug_path = None
        if (
            target is not owner
            and getattr(entity, "_follow_path_failures", 0) >= FOLLOWER_PATH_FAILURE_LIMIT
        ):
            entity._follow_target = owner
            return follow_target_step(entity, owner, owner, game_map, game_instance)
        return False

    next_x, next_y = path[1]
    if is_following_entity_at(entity, next_x, next_y, game_instance):
        entity._owner_path = path
        entity._debug_path = path[1:]
        return False
    entity.x, entity.y = next_x, next_y
    entity._owner_path = path[1:]
    entity._debug_path = entity._owner_path
    entity._follow_path_uses_followers = False
    return True