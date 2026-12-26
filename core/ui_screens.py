import pygame
import graphics
import config
from items.items import CampfireKit, Weapon, Helmet, Armor, Boots, FocusItem, OffHand, Potion, Food, Accessory, Tools, Junk, format_price
from world.world_map import chunk_local_to_world_position, ChunkBiome
from entities.companions import CombatCompanion, CompanionMood, CompanionStance

# ── Palette ──────────────────────────────────────────────────────────────────

_BG          = (10,   8,  10)   # abyss black
_BG_PANEL    = (18,  14,  18)   # obsidian stone

_BG_SLOT     = (24,  18,  22)   # worn granite
_BG_SLOT_ALT = (30,  22,  28)   # deeper stone variation

_BG_SELECTED = (52,  32,  36)   # blood-tinted selection

_BORDER      = (50,  40,  44)   # dark iron
_BORDER_LT   = (78,  64,  68)   # aged steel edge

_ACCENT      = (96,  38,  38)   # dried blood crimson
_ACCENT_GOLD = (118,  88,  34)  # tarnished brass

_GLOW_SEL    = (140,  62,  62)  # crimson glow
_GLOW_EQ     = (176, 132,  52)  # relic gold glow

_TEXT_DIM    = (112, 102,  96)  # dusty parchment
_TEXT_NORMAL = (188, 178, 168)  # aged bone
_TEXT_BRIGHT = (232, 224, 210)  # candlelit ivory

_GOLD        = (164, 124,  52)  # old relic gold
_CYAN        = (72, 132, 136)   # spectral teal
_GREEN       = (74, 122,  76)   # swamp herb green

_RED         = (148,  42,  42)  # coagulated blood
_ORANGE      = (176,  96,  42)  # ember orange

_PURPLE      = (92,  62, 116)   # abyss purple
_WHITE       = (214, 206, 194)  # aged ivory

SLOT_SIZE    = 87   # px — each inventory cell
SLOT_GAP     = 4    # px — gap between cells
SPRITE_PAD   = 6    # px — padding inside each cell around the sprite
COLS         = 5    # inventory grid columns

# ── World map biome colors ──────────────────────────────────────────────────
_MAP_PLAYER    = (232, 200,  90)  # candlelit gold -- current-position marker

WORLD_MAP_MIN_ZOOM = 1    # pixels per tile
WORLD_MAP_MAX_ZOOM = 32
WORLD_MAP_DEFAULT_ZOOM = 4


# ── Font helpers ──────────────────────────────────────────────────────────────
def _f(size, bold=False):
    try:    return pygame.font.SysFont("consolas", size, bold=bold)
    except: return pygame.font.Font(None, size + 2)

def _blit(surf, font, text, color, x, y):
    surf.blit(font.render(str(text), True, color), (x, y))

def _blit_center(surf, font, text, color, cx, y):
    s = font.render(str(text), True, color)
    surf.blit(s, (cx - s.get_width() // 2, y))

def _wrap(font, text, max_w):
    words = str(text).split()
    lines, cur = [], []
    for w in words:
        test = " ".join(cur + [w])
        if font.size(test)[0] <= max_w:
            cur.append(w)
        else:
            if cur: lines.append(" ".join(cur))
            cur = [w]
    if cur: lines.append(" ".join(cur))
    return lines or [""]

def _blit_wrap(surf, font, text, color, x, y, max_w):
    for line in _wrap(font, text, max_w):
        surf.blit(font.render(line, True, color), (x, y))
        y += font.get_linesize() + 2
    return y

def _section_label(surf, font, label, x, y, w):
    h = font.get_linesize()
    pygame.draw.rect(surf, _ACCENT, (x, y + 2, 3, h - 2))
    _blit(surf, font, label, _TEXT_BRIGHT, x + 8, y)
    pygame.draw.line(surf, _BORDER, (x, y + h + 3), (x + w, y + h + 3), 1)
    return y + h + 9

def _save_row(surf, font, label, bonus, proficient, x, y, w):
    dot_color = _GREEN if proficient else _TEXT_DIM
    pygame.draw.circle(surf, dot_color, (x + 5, y + font.get_linesize() // 2), 4)
    _blit(surf, font, label, _TEXT_NORMAL, x + 14, y)
    mod_str = f"+{bonus}" if bonus >= 0 else str(bonus)
    bs = font.render(mod_str, True, _GREEN if proficient else _TEXT_DIM)
    surf.blit(bs, (x + w - bs.get_width(), y))
    return y + font.get_linesize() + 3

def _stat_box(surf, font_big, font_small, label, score, modifier, x, y, size=52):
    pygame.draw.rect(surf, _BG_PANEL, (x, y, size, size), border_radius=4)
    pygame.draw.rect(surf, _BORDER_LT, (x, y, size, size), 1, border_radius=4)
    circ_r  = 11
    circ_cx = x + size // 2
    circ_cy = y + size - circ_r - 2
    pygame.draw.circle(surf, _BG, (circ_cx, circ_cy), circ_r)
    pygame.draw.circle(surf, _BORDER_LT, (circ_cx, circ_cy), circ_r, 1)
    mod_str = f"+{modifier}" if modifier >= 0 else str(modifier)
    ms = font_small.render(mod_str, True, _TEXT_BRIGHT)
    surf.blit(ms, (circ_cx - ms.get_width() // 2, circ_cy - ms.get_height() // 2))
    ss = font_big.render(str(score), True, _TEXT_BRIGHT)
    surf.blit(ss, (circ_cx - ss.get_width() // 2, y + 8))
    ls = font_small.render(label, True, _TEXT_DIM)
    surf.blit(ls, (circ_cx - ls.get_width() // 2, y + size + 2))


# ── Sprite helper ─────────────────────────────────────────────────────────────
def _get_sprite(char, size):
    """Return a pygame Surface with the tile sprite scaled to `size`×`size`."""
    try:
        base = graphics.get_tile_surface(char)
        if base is None:
            raise ValueError
        if base.get_width() != size:
            return pygame.transform.scale(base, (size, size))
        return base
    except Exception:
        s = pygame.Surface((size, size), pygame.SRCALPHA)
        s.fill((40, 40, 55))
        return s


# ── Item-type label ───────────────────────────────────────────────────────────
def _item_type_label(item):
    if isinstance(item, Weapon):   return "Weapon"
    if isinstance(item, Armor):    return "Armor"
    if isinstance(item, OffHand):  return "Off-hand"
    if isinstance(item, Potion):   return "Potion"
    if isinstance(item, Food):     return "Food"
    if isinstance(item, Accessory):return "Accessory"
    if isinstance(item, Tools):    return "Tool"
    if isinstance(item, CampfireKit): return "Tool"
    if isinstance(item, Junk):     return "Junk"
    return type(item).__name__

def _item_type_color(item):
    if isinstance(item, Weapon):   return (180, 80, 80)
    if isinstance(item, Armor):    return _CYAN
    if isinstance(item, OffHand):  return (180, 140, 80)
    if isinstance(item, Potion):   return (160, 80, 200)
    if isinstance(item, Food):     return _GREEN
    if isinstance(item, Accessory):return _GOLD
    if isinstance(item, Tools):    return _ORANGE
    return _TEXT_DIM

def _item_stats(item):
    """Return list of (label, value) stat rows for the detail card."""
    rows = []
    if isinstance(item, Weapon):
        rows += [("Damage", item.damage_dice),
                 ("Styles", ", ".join(item.attack_styles)),
                 ("Dmg Mod", f"+{item.damage_modifier}"),
                 ("Atk Bonus", f"+{item.attack_bonus}"),
                 ("Spell Bonus", f"+{item.spell_bonus}"),
                 ("Two-Handed", "Yes" if item.is_two_handed else "No")]
    elif isinstance(item, Helmet):
        rows += [("AC Bonus", f"+{item.ac_bonus}"),
                 ("Category", item.category or "—"),
                 ("Spell Bonus", f"+{item.spell_bonus}")]
    elif isinstance(item, Armor):
        rows += [("AC Bonus", f"+{item.ac_bonus}"),
                 ("Category", item.category or "—"),
                 ("Spell Bonus", f"+{item.spell_bonus}")]
    elif isinstance(item, Boots):
        rows += [("AC Bonus", f"+{item.ac_bonus}"),
                 ("Category", item.category or "—"),
                 ("Spell Bonus", f"+{item.spell_bonus}")]  
    elif isinstance(item, FocusItem):
        rows += [("Spell Bonus", f"+{item.spell_bonus}"),
                 ("Category", item.category or "—")]  
    elif isinstance(item, OffHand):
        if item.ac_bonus:
            rows.append(("Defense", f"+{item.ac_bonus}"))
        if item.damage_dice:
            rows += [("Damage", item.damage_dice),
                     ("Styles", ", ".join(item.attack_styles) or "—"),
                     ("Dmg Mod", f"+{item.damage_modifier}"),
                     ("Atk Bonus", f"+{item.attack_bonus}"),
                     ("Spell Bonus", f"+{item.spell_bonus}")]
    elif isinstance(item, Potion):
        rows += [("Effect", item.effect_type),
                 ("Value", item.effect_value)]
    elif isinstance(item, Food):
        rows += [("Hunger", f"+{item.healing_value}")]
    if hasattr(item, "price") and item.price:
        rows.append(("Price", format_price(item.price)))
    if getattr(item, "count", 1) > 1:
        rows.insert(0, ("Quantity", item.count))
    return rows


# ── Draw one inventory slot cell ──────────────────────────────────────────────
def _draw_slot(surf, item, x, y, selected=False, size=SLOT_SIZE):
    sprite_size = size - SPRITE_PAD * 2

    # background
    bg = _BG_SELECTED if selected else _BG_SLOT
    pygame.draw.rect(surf, bg, (x, y, size, size), border_radius=5)

    # border / glow
    if selected:
        pygame.draw.rect(surf, _GLOW_SEL, (x, y, size, size), 2, border_radius=5)
        # outer glow ring
        glow = pygame.Surface((size + 6, size + 6), pygame.SRCALPHA)
        pygame.draw.rect(glow, (*_GLOW_SEL, 60), (0, 0, size + 6, size + 6), 3, border_radius=7)
        surf.blit(glow, (x - 3, y - 3))
    else:
        pygame.draw.rect(surf, _BORDER, (x, y, size, size), 1, border_radius=5)

    if item is None:
        # empty: dashed cross lines
        cx, cy = x + size // 2, y + size // 2
        pygame.draw.line(surf, _BORDER_LT, (cx - 6, cy), (cx + 6, cy), 1)
        pygame.draw.line(surf, _BORDER_LT, (cx, cy - 6), (cx, cy + 6), 1)
        return

    # sprite
    sprite = _get_sprite(item.char, sprite_size)
    surf.blit(sprite, (x + SPRITE_PAD, y + SPRITE_PAD))

    # rarity corner dot — just use item color
    pygame.draw.circle(surf, item.color, (x + size - 5, y + 5), 3)

    # stack count — bold, high-contrast, bottom-right — the badge index
    # numbers used to occupy so it reads at a glance without a legend.
    if getattr(item, "count", 1) > 1:
        fCount = _f(max(13, size // 4), bold=True)
        count_text = f"x{item.count}"
        shadow = fCount.render(count_text, True, (0, 0, 0))
        label  = fCount.render(count_text, True, _GOLD)
        tx = x + size - label.get_width() - 3
        ty = y + size - label.get_height() - 2
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            surf.blit(shadow, (tx + ox, ty + oy))
        surf.blit(label, (tx, ty))


# ── Draw an equipment slot (labeled, fixed position) ─────────────────────────
def _draw_equip_slot(surf, item, label, x, y, size=SLOT_SIZE, font_label=None):
    fSm = font_label or _f(10)
    sprite_size = size - SPRITE_PAD * 2

    # slot box
    eq = item is not None
    bg = (18, 24, 32) if eq else _BG_SLOT
    bc = _GLOW_EQ if eq else _BORDER
    pygame.draw.rect(surf, bg, (x, y, size, size), border_radius=5)
    pygame.draw.rect(surf, bc, (x, y, size, size), 1 if not eq else 2, border_radius=5)

    if item:
        sprite = _get_sprite(item.char, sprite_size)
        surf.blit(sprite, (x + SPRITE_PAD, y + SPRITE_PAD))
        # gold glow
        glow = pygame.Surface((size + 4, size + 4), pygame.SRCALPHA)
        pygame.draw.rect(glow, (*_GLOW_EQ, 50), (0, 0, size + 4, size + 4), 2, border_radius=6)
        surf.blit(glow, (x - 2, y - 2))
    else:
        cx, cy = x + size // 2, y + size // 2
        pygame.draw.line(surf, _BORDER_LT, (cx - 8, cy), (cx + 8, cy), 1)
        pygame.draw.line(surf, _BORDER_LT, (cx, cy - 8), (cx, cy + 8), 1)

    # label below
    ls = fSm.render(label, True, _GOLD if eq else _TEXT_DIM)
    surf.blit(ls, (x + size // 2 - ls.get_width() // 2, y + size + 2))


# ── Detail card (right column) ────────────────────────────────────────────────
def _draw_detail_card(surf, item, x, y, w, h):
    fSec  = _f(16, bold=True)
    fInfo = _f(14)
    fSm   = _f(12)
    fBig  = _f(14, bold=True)

    pygame.draw.rect(surf, _BG_PANEL, (x, y, w, h), border_radius=6)
    pygame.draw.rect(surf, _BORDER_LT, (x, y, w, h), 1, border_radius=6)

    pad = 10
    cx  = x + w // 2
    iy  = y + pad

    if item is None:
        msg = _f(12).render("Select an item", True, _TEXT_DIM)
        surf.blit(msg, (cx - msg.get_width() // 2, y + h // 2 - msg.get_height() // 2))
        return

    # large sprite
    SPRITE_BIG = min(72, w - pad * 2)
    sprite = _get_sprite(item.char, SPRITE_BIG)
    # tint with item color
    tinted = sprite.copy()
    surf.blit(tinted, (cx - SPRITE_BIG // 2, iy))
    iy += SPRITE_BIG + 8

    # type badge
    type_label = _item_type_label(item)
    type_color = _item_type_color(item)
    tl = fSm.render(type_label, True, type_color)
    tw = tl.get_width() + 12
    pygame.draw.rect(surf, (*type_color, 30), (cx - tw // 2, iy, tw, tl.get_height() + 4), border_radius=3)
    pygame.draw.rect(surf, type_color,        (cx - tw // 2, iy, tw, tl.get_height() + 4), 1, border_radius=3)
    surf.blit(tl, (cx - tl.get_width() // 2, iy + 2))
    iy += tl.get_height() + 10

    # item name
    nl = fBig.render(item.name, True, item.color)
    if nl.get_width() > w - pad * 2:
        iy = _blit_wrap(surf, fSec, item.name, item.color, x + pad, iy, w - pad * 2)
    else:
        surf.blit(nl, (cx - nl.get_width() // 2, iy))
        iy += nl.get_height() + 4

    # divider
    pygame.draw.line(surf, _BORDER, (x + pad, iy), (x + w - pad, iy), 1)
    iy += 8

    # stats
    stats = _item_stats(item)
    for label, val in stats:
        _blit(surf, fSm, label, _TEXT_DIM, x + pad, iy)
        vs = fInfo.render(str(val), True, _CYAN)
        surf.blit(vs, (x + w - vs.get_width() - pad, iy))
        iy += fInfo.get_linesize() + 4

    if stats:
        pygame.draw.line(surf, _BORDER, (x + pad, iy), (x + w - pad, iy), 1)
        iy += 8

    # description
    if hasattr(item, "description") and item.description:
        _blit_wrap(surf, fSm, item.description, _TEXT_DIM, x + pad, iy, w - pad * 2)


# ═══════════════════════════════════════════════════════════════════════════════
# INVENTORY SCREEN
# ═══════════════════════════════════════════════════════════════════════════════
def render_inventory_screen(game):
    surf = game.inventory_ui_surface
    surf.fill((0, 0, 0, 0))
    player  = game.player
    SW = surf.get_width()
    SH = surf.get_height()

    PAD  = 12
    fHdr = _f(16, bold=True)
    fSec = _f(18, bold=True)
    fSm  = _f(14)
    fXs  = _f(14)

    # ── Column layout ────────────────────────────────────────────────────
    # Left: item grid  |  Center: paper-doll  |  Right: detail card
    DETAIL_W = max(160, int(SW * 0.24))
    DOLL_W   = max(180, int(SW * 0.28))
    GRID_W   = SW - DOLL_W - DETAIL_W - PAD * 4

    grid_x   = PAD
    doll_x   = grid_x + GRID_W + PAD
    detail_x = doll_x + DOLL_W + PAD

    # Reset slot rect dicts so mouse handler can detect clicks each frame
    game._equip_slot_rects = {}
    game._inventory_slot_rects = {}

    # panel backgrounds
    for px2, pw in ((grid_x, GRID_W), (doll_x, DOLL_W), (detail_x, DETAIL_W)):
        r = pygame.Rect(px2, PAD, pw, SH - PAD * 2)
        pygame.draw.rect(surf, _BG_PANEL, r, border_radius=6)
        pygame.draw.rect(surf, _BORDER,   r, 1, border_radius=6)

    # ── LEFT: inventory grid ─────────────────────────────────────────────
    y = PAD + 10
    _blit(surf, fHdr, "INVENTORY", _TEXT_BRIGHT, grid_x + 8, y)
    cap_s = fSm.render(f"{len(player.inventory.items)}/{player.inventory.capacity}", True, _GOLD)
    surf.blit(cap_s, (grid_x + GRID_W - cap_s.get_width() - 8, y + 2))
    y += fHdr.get_linesize() + 6
    pygame.draw.line(surf, _BORDER, (grid_x + 6, y), (grid_x + GRID_W - 6, y), 1)
    y += 8

    items    = player.inventory.items
    sel_idx  = game.selected_inventory_index
    sel_item = items[sel_idx] if 0 <= sel_idx < len(items) else None

    # grid cells — always exactly COLS columns, slot size scales to fit
    grid_inner_w = GRID_W - PAD * 2
    cols         = COLS
    slot_size    = (grid_inner_w - SLOT_GAP * (cols - 1)) // cols
    slot_size    = max(32, slot_size)  # never smaller than 32px
    cell         = slot_size + SLOT_GAP
    gx0          = grid_x + PAD

    for i in range(player.inventory.capacity):
        item = items[i] if i < len(items) else None
        col  = i % cols
        row  = i // cols
        cx   = gx0 + col * cell
        cy   = y   + row * cell
        _draw_slot(surf, item, cx, cy, selected=(i == sel_idx), size=slot_size)
        game._inventory_slot_rects[i] = pygame.Rect(cx, cy, slot_size, slot_size)

    # hints at bottom of grid
    hints = ["WASD / arrows  navigate", "Left-click  equip", "Right-click  options"]
    hy = PAD + SH - PAD * 2 - len(hints) * (fXs.get_linesize() + 3) - 6
    for h in hints:
        hs = fXs.render(h, True, _TEXT_DIM)
        surf.blit(hs, (grid_x + GRID_W // 2 - hs.get_width() // 2, hy))
        hy += fXs.get_linesize() + 3

    # ── CENTER: paper-doll ───────────────────────────────────────────────
    dy      = PAD + 10
    doll_cx = doll_x + DOLL_W // 2
    _blit_center(surf, fHdr, "EQUIPPED", _TEXT_BRIGHT, doll_cx, dy) 
    dy += fHdr.get_linesize() + 6
    pygame.draw.line(surf, _BORDER, (doll_x + 6, dy), (doll_x + DOLL_W - 6, dy), 1)
    dy += 10

    equipped_weapon, equipped_armor, equipped_off_hand, \
        equipped_acc1, equipped_acc2, \
        equipped_helmet, equipped_boots, equipped_focus = player.get_equipped_items()

    EQ = 48   # equipment slot size
    EQ_GAP = 8

    # Player avatar — large, centered
    AVATAR_SIZE = 100
    avatar = _get_sprite(player.char, AVATAR_SIZE)
    # tint avatar with player color
    av_tinted = avatar.copy()
    av_x = doll_cx - AVATAR_SIZE // 2
    av_y = dy + EQ + EQ_GAP * 2
    surf.blit(av_tinted, (av_x, av_y)) 

    # Avatar border
    pygame.draw.rect(surf, _BORDER_LT,
                     (av_x - 4, av_y - 4, AVATAR_SIZE + 8, AVATAR_SIZE + 8),
                     1, border_radius=5)
    # Name under avatar
    ns = fXs.render(player.name, True, player.color) 
    surf.blit(ns, (doll_cx - ns.get_width() // 2, av_y + AVATAR_SIZE + 10))
    cs = fXs.render(f"Lv {player.level}  {getattr(player, 'class_name', '')}", True, _TEXT_DIM)
    surf.blit(cs, (doll_cx - cs.get_width() // 2, av_y + AVATAR_SIZE + 10 + fSm.get_linesize() + 2)) 

    # Equipment slots arranged around the avatar:
    #   Weapon (top-left) | Armor (top-right)
    #   Off-hand (mid-left) | Acc1 (mid-right)
    #   Acc2 (bottom-center)

    left_x  = doll_x + PAD
    right_x = doll_x + DOLL_W - PAD - EQ
    top_y   = dy + 8

    _draw_equip_slot(surf, equipped_weapon,   "Weapon",   left_x,  top_y, EQ, fXs)
    game._equip_slot_rects["weapon"]   = pygame.Rect(left_x,  top_y, EQ, EQ)
    _draw_equip_slot(surf, equipped_helmet, "Helmet", right_x,  top_y, EQ, fXs)
    game._equip_slot_rects["helmet"] = pygame.Rect(right_x, top_y, EQ, EQ)

    mid_y = top_y + (AVATAR_SIZE - EQ) * 1.5
    _draw_equip_slot(surf, equipped_off_hand, "Off-hand", left_x,  mid_y, EQ, fXs)
    game._equip_slot_rects["off_hand"] = pygame.Rect(left_x,  mid_y, EQ, EQ)
    _draw_equip_slot(surf, equipped_armor,    "Armor",    right_x, mid_y, EQ, fXs)
    game._equip_slot_rects["armor"]    = pygame.Rect(right_x, mid_y, EQ, EQ)

    bot_y  = mid_y + (AVATAR_SIZE - EQ) * 1.5
    _draw_equip_slot(surf, equipped_focus,  "Focus",  left_x, bot_y, EQ, fXs)
    game._equip_slot_rects["focus"]  = pygame.Rect(left_x, bot_y, EQ, EQ)
    _draw_equip_slot(surf, equipped_boots,  "Boots",  right_x, bot_y, EQ, fXs)
    game._equip_slot_rects["boots"]  = pygame.Rect(right_x, bot_y, EQ, EQ)

    # Row 3: Helmet (left) | Focus (center) | Boots (right)
    row3_y = bot_y + (AVATAR_SIZE - EQ) * 1.5
    _draw_equip_slot(surf, equipped_acc1,     "Acc. 1",   left_x, row3_y, EQ, fXs)
    game._equip_slot_rects["acc1"]     = pygame.Rect(left_x, row3_y, EQ, EQ)
    _draw_equip_slot(surf, equipped_acc2, "Acc. 2", right_x, row3_y, EQ, fXs)
    game._equip_slot_rects["acc2"] = pygame.Rect(right_x, row3_y, EQ, EQ)

    # Quick stats block
    qs_y = row3_y + EQ + fXs.get_linesize() * 2
    hp_pct = player.hp / player.max_hp if player.max_hp else 0
    hp_col = _RED if hp_pct < 0.33 else _GOLD if hp_pct < 0.66 else _GREEN
    bar_w  = DOLL_W - PAD * 4
    bar_h  = 14
    bx     = doll_x + PAD * 2
    pygame.draw.rect(surf, (30, 30, 40), (bx, qs_y, bar_w, bar_h), border_radius=3)
    fw = max(0, int(bar_w * hp_pct))
    if fw: pygame.draw.rect(surf, hp_col, (bx, qs_y, fw, bar_h), border_radius=3)
    pygame.draw.rect(surf, _BORDER_LT, (bx, qs_y, bar_w, bar_h), 1, border_radius=3)
    hp_lbl = fXs.render(f"HP  {player.hp}/{player.max_hp}", True, _TEXT_BRIGHT)
    surf.blit(hp_lbl, (bx + bar_w // 2 - hp_lbl.get_width() // 2,
                       qs_y + bar_h // 2 - hp_lbl.get_height() // 2))
    qs_y += bar_h + 12

    for label, val, col in [
        ("AC",       player.armor_class,        _CYAN),
        ("Atk Bon",  f"+{player.attack_bonus}", _TEXT_NORMAL),
        ("Atk Power", f"{player.attack_power}", _TEXT_NORMAL),
        ("Spell Bon", f"+{player.spell_bonus}",  _TEXT_NORMAL),
        ("Gold",     f"{player.gold}g {player.silver}s {player.copper}c", _GOLD),
    ]:
        _blit(surf, fXs, label, _TEXT_DIM, bx, qs_y)
        vs = fXs.render(str(val), True, col)
        surf.blit(vs, (bx + bar_w - vs.get_width(), qs_y))
        qs_y += fXs.get_linesize() + 4

    # qs_y += bar_h + 4
    # pygame.draw.line(surf, _BORDER, (doll_x + 6, qs_y - 6),
    #                  (doll_x + DOLL_W - 6, qs_y - 6), 1)

    qs_y += bar_h + 2
    qs_y = _section_label(surf, fSec, "PROFICIENCIES", bx, qs_y, fw)
    all_profs = (getattr(player, "skill_proficiencies", []) +
                 getattr(player, "weapon_proficiencies", []) +
                 getattr(player, "armor_proficiencies", []))
    if all_profs:
        _blit_wrap(surf, fSm, ", ".join(all_profs), _TEXT_NORMAL, bx, qs_y, fw)
    else:
        _blit(surf, fSm, "None", _TEXT_DIM, bx, qs_y)        


    # fHdr = _f(19, bold=True)
    # fSm  = _f(12)
    # fBig = _f(17, bold=True)
    # content_y = qs_y + (AVATAR_SIZE - EQ) // 2
    # col_w     = DOLL_W - PAD * 2
    # col1_x    = PAD * 3 + GRID_W    
    # y1 = content_y + 6
    # BOX  = 60; GAP = 6
    # bx0  = col1_x + (col_w - (3 * BOX + 2 * GAP)) // 2
    # for row in range(2):
    #     for col in range(3):
    #         idx = row * 3 + col
    #         attrs = [
    #             ("STR", player.strength,     player.get_ability_modifier(player.strength)),
    #             ("DEX", player.dexterity,    player.get_ability_modifier(player.dexterity)),
    #             ("CON", player.constitution, player.get_ability_modifier(player.constitution)),
    #             ("INT", player.intelligence, player.get_ability_modifier(player.intelligence)),
    #             ("WIS", player.wisdom,       player.get_ability_modifier(player.wisdom)),
    #             ("CHA", player.charisma,     player.get_ability_modifier(player.charisma)),
    #         ]
    #         if idx >= len(attrs): break
    #         _stat_box(surf, fBig, fSm, attrs[idx][0], attrs[idx][1], attrs[idx][2],
    #                   bx0 + col * (BOX + GAP),
    #                   y1  + row * (BOX + fSm.get_linesize() + GAP + 6), BOX)    

    # ── RIGHT: detail card ───────────────────────────────────────────────
    _draw_detail_card(surf, sel_item,
                      detail_x + 2, PAD + 2,
                      DETAIL_W - 4, SH - PAD * 2 - 4)


# ═══════════════════════════════════════════════════════════════════════════════
# INVENTORY ACTION POPUP
# ═══════════════════════════════════════════════════════════════════════════════
def render_inventory_menu_popup(game):
    if not game.selected_inventory_item:
        return
    item  = game.selected_inventory_item
    fSec  = _f(14, bold=True)
    fInfo = _f(12)
    fSm   = _f(12)
    PW, PH = 230, 195
    surf   = game.inventory_ui_surface
    px = surf.get_width()  // 2 - PW // 2
    py = surf.get_height() // 2 - PH // 2

    popup = pygame.Surface((PW, PH), pygame.SRCALPHA)
    popup.fill((12, 12, 18, 245))
    pygame.draw.rect(popup, _BORDER_LT, popup.get_rect(), 1, border_radius=7)

    # sprite + name
    sp = _get_sprite(item.char, 32)
    popup.blit(sp, (PW // 2 - 16, 10))
    name_text = item.name if item.count <= 1 else f"{item.name} x{item.count}"
    ns = fSec.render(name_text, True, item.color)
    if ns.get_width() > PW - 16:
        ns = _f(11, bold=True).render(name_text, True, item.color)
    popup.blit(ns, (PW // 2 - ns.get_width() // 2, 46))

    tc = _item_type_color(item)
    tl = fSm.render(_item_type_label(item), True, tc)
    popup.blit(tl, (PW // 2 - tl.get_width() // 2, 46 + fSec.get_linesize() + 1))
    pygame.draw.line(popup, _BORDER, (12, 80), (PW - 12, 80), 1)

    y = 88
    for label, is_cancel in [
        ("[U]  Use",           False),
        ("[E]  Equip / Unequip", False),
        ("[D]  Drop",          False),
        ("[Q/E]  Quick Bar",   False),
        ("[C]  Cancel",        True),
    ]:
        is_use = "Use" in label and isinstance(item, CampfireKit)
        col    = _GREEN if is_use else _TEXT_DIM if is_cancel else _TEXT_NORMAL
        ls     = fInfo.render(label, True, col)
        popup.blit(ls, (PW // 2 - ls.get_width() // 2, y))
        y += fInfo.get_linesize() + 5

    game.screen.blit(popup, (px, py))


# ═══════════════════════════════════════════════════════════════════════════════
# CHARACTER SHEET  (DnD-style)
# ═══════════════════════════════════════════════════════════════════════════════
def render_character_menu(game):
    surf = game.inventory_ui_surface
    surf.fill((0, 0, 0, 0))
    player  = game.player
    SW = surf.get_width()
    SH = surf.get_height()
    PAD  = 14

    fHdr = _f(20, bold=True)
    fSec = _f(18, bold=True)
    fN   = _f(16)
    fSm  = _f(14)
    fBig = _f(16, bold=True)

    pygame.draw.rect(surf, _BG, (0, 0, SW, SH))
    pygame.draw.rect(surf, _BORDER, (PAD, PAD, SW - PAD*2, SH - PAD*2), 1, border_radius=4)

    title_rect = pygame.Rect(PAD, PAD, SW - PAD*2, 36)
    pygame.draw.rect(surf, _BG_PANEL, title_rect)
    pygame.draw.rect(surf, _ACCENT_GOLD, title_rect, 1)
    _blit_center(surf, fHdr, "CHARACTER  SHEET", _GOLD, SW // 2, PAD + 8)

    content_y = PAD + 44
    content_h = SH - content_y - PAD
    col_w     = (SW - PAD * 6) // 3
    col1_x    = PAD * 2.15
    col2_x    = col1_x + col_w + PAD
    col3_x    = col2_x + col_w + PAD

    for cx in (col1_x, col2_x, col3_x):
        r = pygame.Rect(cx - 6, content_y, col_w + 8, content_h)
        pygame.draw.rect(surf, _BG_PANEL, r, border_radius=4)
        pygame.draw.rect(surf, _BORDER,   r, 1, border_radius=4)

    # ── Column 1: Identity + Ability Scores ──────────────────────────────
    y1 = content_y + 8
    y1 = _section_label(surf, fSec, "IDENTITY", col1_x, y1, col_w)
    race_name = getattr(player.race, "name", "Unknown") if hasattr(player, "race") else "Unknown"
    for label, val in [
        ("Name",  player.name),
        ("Class", getattr(player, "class_name", "?")),
        ("Race",  race_name),
        ("Level", player.level),
        ("XP",    f"{player.current_xp} / {player.xp_to_next_level}"),
        ("Gold",  f"{player.gold}g {player.silver}s {player.copper}c"),
    ]:
        _blit(surf, fSm, label, _TEXT_DIM, col1_x, y1)
        vs = fN.render(str(val), True, _TEXT_BRIGHT)
        surf.blit(vs, (col1_x + col_w - vs.get_width(), y1))
        y1 += fN.get_linesize() + 3
        pygame.draw.line(surf, _BORDER, (col1_x, y1), (col1_x + col_w, y1), 1)
        y1 += 3
    y1 += 8
    y1 = _section_label(surf, fSec, "ABILITY SCORES", col1_x, y1, col_w)

    BOX  = 52; GAP = 6
    bx0  = col1_x + (col_w - (3 * BOX + 2 * GAP)) // 2
    for row in range(2):
        for col in range(3):
            idx = row * 3 + col
            attrs = [
                ("STR", player.strength,     player.get_ability_modifier(player.strength)),
                ("DEX", player.dexterity,    player.get_ability_modifier(player.dexterity)),
                ("CON", player.constitution, player.get_ability_modifier(player.constitution)),
                ("INT", player.intelligence, player.get_ability_modifier(player.intelligence)),
                ("WIS", player.wisdom,       player.get_ability_modifier(player.wisdom)),
                ("CHA", player.charisma,     player.get_ability_modifier(player.charisma)),
            ]
            if idx >= len(attrs): break
            _stat_box(surf, fBig, fSm, attrs[idx][0], attrs[idx][1], attrs[idx][2],
                      bx0 + col * (BOX + GAP),
                      y1  + row * (BOX + fSm.get_linesize() + GAP + 6), BOX)

    # ── Column 2: Combat + Saving Throws + Proficiencies ─────────────────
    y2 = content_y + 8
    y2 = _section_label(surf, fSec, "COMBAT", col2_x, y2, col_w)
    hp_pct = player.hp / player.max_hp if player.max_hp else 0
    hp_col = _RED if hp_pct < 0.33 else _GOLD if hp_pct < 0.66 else _GREEN
    bar_h  = 14
    pygame.draw.rect(surf, (30, 30, 40), (col2_x, y2, col_w, bar_h), border_radius=3)
    fw = max(0, int(col_w * hp_pct))
    if fw: pygame.draw.rect(surf, hp_col, (col2_x, y2, fw, bar_h), border_radius=3)
    pygame.draw.rect(surf, _BORDER_LT, (col2_x, y2, col_w, bar_h), 1, border_radius=3)
    hp_s = fSm.render(f"HP  {player.hp}/{player.max_hp}", True, _TEXT_BRIGHT)
    surf.blit(hp_s, (col2_x + col_w // 2 - hp_s.get_width() // 2,
                     y2 + bar_h // 2 - hp_s.get_height() // 2))
    y2 += bar_h + 8
    for label, val in [
        ("Armor Class",       player.armor_class),
        ("Initiative",        f"+{player.get_ability_modifier(player.dexterity)}"),
        ("Proficiency Bonus", f"+{player.proficiency_bonus}"),
        ("Attack Bonus",      f"+{player.attack_bonus}"),
        ("Attack Power",      f"+{player.attack_power}"),
        ("Spell Bonus",       f"+{player.spell_bonus}"),
    ]:
        _blit(surf, fSm, label, _TEXT_DIM, col2_x, y2)
        vs = fN.render(str(val), True, _CYAN)
        surf.blit(vs, (col2_x + col_w - vs.get_width(), y2))
        y2 += fN.get_linesize() + 4
    y2 += 8
    y2 = _section_label(surf, fSec, "SAVING THROWS", col2_x, y2, col_w)
    for name, bonus, prof in [
        ("Strength",     player.get_saving_throw_bonus("STR"), player.saving_throw_proficiencies["STR"]),
        ("Dexterity",    player.get_saving_throw_bonus("DEX"), player.saving_throw_proficiencies["DEX"]),
        ("Constitution", player.get_saving_throw_bonus("CON"), player.saving_throw_proficiencies["CON"]),
        ("Intelligence", player.get_saving_throw_bonus("INT"), player.saving_throw_proficiencies["INT"]),
        ("Wisdom",       player.get_saving_throw_bonus("WIS"), player.saving_throw_proficiencies["WIS"]),
        ("Charisma",     player.get_saving_throw_bonus("CHA"), player.saving_throw_proficiencies["CHA"]),
    ]:
        y2 = _save_row(surf, fSm, name, bonus, prof, col2_x, y2, col_w)
    y2 += 8
    y2 = _section_label(surf, fSec, "PROFICIENCIES", col2_x, y2, col_w)
    all_profs = (getattr(player, "skill_proficiencies", []) +
                 getattr(player, "weapon_proficiencies", []) +
                 getattr(player, "armor_proficiencies", []))
    if all_profs:
        _blit_wrap(surf, fSm, ", ".join(all_profs), _TEXT_NORMAL, col2_x, y2, col_w)
    else:
        _blit(surf, fSm, "None", _TEXT_DIM, col2_x, y2)

    # ── Column 3: Equipment + Effects + Resistances ───────────────────────
    y3 = content_y + 8
    y3 = _section_label(surf, fSec, "EQUIPMENT", col3_x, y3, col_w)
    equipped_weapon, equipped_armor, equipped_off_hand, \
        equipped_acc1, equipped_acc2, \
        equipped_helmet, equipped_boots, equipped_focus = player.get_equipped_items()
    for slot_label, item in [
        ("Weapon",   equipped_weapon),
        ("Armor",    equipped_armor),
        ("Off-hand", equipped_off_hand),
        ("Acc. 1",   equipped_acc1),
        ("Acc. 2",   equipped_acc2),
        ("Helmet",   equipped_helmet),
        ("Boots",    equipped_boots),
        ("Focus",    equipped_focus),
    ]:
        _blit(surf, fSm, slot_label, _TEXT_DIM, col3_x, y3)
        val = item.name if item else "— empty —"
        col = item.color if item else _TEXT_DIM
        vl  = fSm.render(val if len(val) < 22 else val[:21] + "...", True, col)
        surf.blit(vl, (col3_x + col_w - vl.get_width(), y3))
        y3 += fSm.get_linesize() + 3
        pygame.draw.line(surf, _BORDER, (col3_x, y3), (col3_x + col_w, y3), 1)
        y3 += 4
    y3 += 8
    y3 = _section_label(surf, fSec, "STATUS EFFECTS", col3_x, y3, col_w)
    effects = getattr(player, "active_status_effects", [])
    if not effects:
        _blit(surf, fSm, "None", _TEXT_DIM, col3_x, y3)
        y3 += fSm.get_linesize() + 4
    else:
        for eff in effects:
            turns = getattr(eff, "turns_left", "?")
            tag   = f"{eff.name}  ({turns}t)"
            ts    = fSm.render(tag, True, _ORANGE)
            tw    = ts.get_width() + 10
            pygame.draw.rect(surf, (35, 22, 10), (col3_x, y3, tw, ts.get_height() + 4), border_radius=3)
            pygame.draw.rect(surf, _ORANGE,      (col3_x, y3, tw, ts.get_height() + 4), 1, border_radius=3)
            surf.blit(ts, (col3_x + 5, y3 + 2))
            y3 += ts.get_height() + 8
    y3 += 4
    y3 = _section_label(surf, fSec, "DAMAGE RESISTANCES", col3_x, y3, col_w)
    resistances = getattr(player, "damage_resistances", [])
    if resistances:
        _blit_wrap(surf, fSm, ", ".join(resistances), _GREEN, col3_x, y3, col_w)
    else:
        _blit(surf, fSm, "None", _TEXT_DIM, col3_x, y3)

    hint = fSm.render("C  close   |   I  inventory", True, _TEXT_DIM)
    surf.blit(hint, (SW // 2 - hint.get_width() // 2, SH - PAD - hint.get_height()))

    y3 += 32
    y3 = _section_label(surf, fSec, "ABILITIES", col3_x, y3, col_w)

    # List all Abilities of the player (Spells, Class Features, Racial Traits, etc.)

    all_profs = (getattr(player, "abilities", []))
    if all_profs:
        _blit_wrap(surf, fSm, ", ".join(all_profs), _TEXT_NORMAL, col3_x, y3, col_w)
    else:
        _blit(surf, fSm, "None", _TEXT_DIM, col3_x, y3)


def _build_explored_world_surface(game):
    """
    Stitch every visited chunk's explored tiles into one Surface at one
    pixel per tile. Returns (surface, world position of its top-left).
    """
    active_coord = getattr(game, "overworld_chunk_coord", None)
    active_fov = getattr(game, "fov", None)

    tiles = {}  # (world_x, world_y) -> color
    for chunk_coord, chunk in game.overworld_chunks.items():
        chunk_map = chunk["map"]
        is_active = chunk_coord == active_coord
        for local_x, local_y in chunk["fov"].explored:
            tile = chunk_map.tiles[local_y][local_x]
            if is_active and active_fov is not None and active_fov.get_visibility_type(local_x, local_y) in ("player", "torch", "darkvision"):
                color = tile.color
            else:
                color = tile.dark_color
            tiles[chunk_local_to_world_position(chunk_coord, (local_x, local_y))] = color

    if not tiles:
        return None, (0, 0)

    xs = [x for x, _ in tiles]
    ys = [y for _, y in tiles]
    min_x, min_y = min(xs), min(ys)

    out = pygame.Surface((max(xs) - min_x + 1, max(ys) - min_y + 1), pygame.SRCALPHA)
    for (world_x, world_y), color in tiles.items():
        out.set_at((world_x - min_x, world_y - min_y), color)

    return out, (min_x, min_y)


def _draw_world_view(game, size):
    out = pygame.Surface(size, pygame.SRCALPHA)
    tile_px = max(WORLD_MAP_MIN_ZOOM, min(WORLD_MAP_MAX_ZOOM, round(game.world_map_view_zoom)))
    cursor_x, cursor_y = game.world_map_cursor
    center_x, center_y = size[0] // 2 - tile_px // 2, size[1] // 2 - tile_px // 2

    def _to_view(world_x, world_y):
        return center_x + (world_x - cursor_x) * tile_px, center_y + (world_y - cursor_y) * tile_px

    base = game.world_map_view_surface
    if base is not None:
        origin_x, origin_y = game.world_map_view_origin
        cols, rows = size[0] // tile_px + 3, size[1] // tile_px + 3
        visible = pygame.Rect(cursor_x - origin_x - cols // 2, cursor_y - origin_y - rows // 2, cols, rows)
        visible = visible.clip(base.get_rect())
        if visible.width and visible.height:
            scaled = pygame.transform.scale(base.subsurface(visible), (visible.width * tile_px, visible.height * tile_px))
            out.blit(scaled, _to_view(visible.x + origin_x, visible.y + origin_y))

    marker = max(tile_px * 2, 5)
    player_x, player_y = _to_view(*game.world_map_player)
    pygame.draw.rect(out, _MAP_PLAYER, (player_x + tile_px // 2 - marker // 2, player_y + tile_px // 2 - marker // 2, marker, marker), max(1, marker // 4))

    box = max(tile_px + 4, 9)
    pygame.draw.rect(out, _TEXT_BRIGHT, (center_x + tile_px // 2 - box // 2, center_y + tile_px // 2 - box // 2, box, box), 2)

    return out


def render_world_map_screen(game):
    """
    Full-screen world map (GameState.WORLD_MAP_VIEW, toggled with M),
    centred on the movable cursor. The stitched tiles are cached and only
    rebuilt when game.world_map_view_dirty is set.
    """
    surf = game.inventory_ui_surface
    surf.fill((0, 0, 0, 0))
    SW, SH = surf.get_width(), surf.get_height()
    PAD = 14
    
    fSm  = _f(14)

    pygame.draw.rect(surf, _BG, (0, 0, SW, SH))
    pygame.draw.rect(surf, _BORDER, (PAD, PAD, SW - PAD * 2, SH - PAD * 2), 1, border_radius=4)

    content_rect = pygame.Rect(PAD, PAD, SW - PAD * 2, SH - PAD * 2 - 44 - 20)
    pygame.draw.rect(surf, _BG_PANEL, content_rect, border_radius=4)
    pygame.draw.rect(surf, _BORDER, content_rect, 1, border_radius=4)

    chunks = getattr(game, "overworld_chunks", {})
    if not chunks:
        _blit_center(surf, fSm, "Nothing charted yet.", _TEXT_DIM, SW // 2, content_rect.centery)
    else:
        if game.world_map_view_dirty:
            game.world_map_view_surface, game.world_map_view_origin = _build_explored_world_surface(game)
            game.world_map_view_dirty = False
        view = _draw_world_view(game, (content_rect.width - 8, content_rect.height - 8))
        surf.blit(view, (content_rect.x + 4, content_rect.y + 4))

    status_y = content_rect.bottom + 6
    world_map = getattr(game, "world_map", None)
    player_coord = getattr(game, "overworld_chunk_coord", None)
    if world_map is not None and player_coord is not None and player_coord in chunks:
        region = world_map.region_name_at(player_coord) or "Uncharted"
        chunk_biome = chunks[player_coord].get("biome")
        if chunk_biome is not None:
            biome_label = "Sea" if chunk_biome is ChunkBiome.OCEAN else chunk_biome.value.title()
            _blit_center(surf, fSm, f"You stand in the {region} ({biome_label})", _TEXT_BRIGHT, SW // 2, status_y)

    if chunks:
        _blit_center(surf, fSm, game.describe_world_map_cursor(), _TEXT_NORMAL, SW // 2, status_y + 20)

    hint = fSm.render("M  close   |   WASD / arrows  move (Shift x10)   |   Enter  travel   |   +/-  zoom", True, _TEXT_DIM)
    surf.blit(hint, (SW // 2 - hint.get_width() // 2, SH - PAD - hint.get_height()))


# ═══════════════════════════════════════════════════════════════════════════════
# PARTY (COMPANION) MENU
# ═══════════════════════════════════════════════════════════════════════════════
PARTY_SLOTS = [
    ("weapon",   "Weapon"),
    ("helmet",   "Helmet"),
    ("off_hand", "Off-hand"),
    ("armor",    "Armor"),
    ("focus",    "Focus"),
    ("boots",    "Boots"),
]

_MOOD_COLORS = {
    CompanionMood.NEUTRAL: _TEXT_NORMAL,
    CompanionMood.SAD:     (220, 200, 120),
    CompanionMood.ANGRY:   (255, 100, 100),
}


def _signed(value):
    return f"+{value}" if value >= 0 else str(value)


def _draw_hp_bar(surf, font, x, y, w, h, hp, max_hp, downed=False):
    pct = hp / max_hp if max_hp else 0
    color = _RED if downed or pct < 0.33 else _GOLD if pct < 0.66 else _GREEN
    pygame.draw.rect(surf, (30, 30, 40), (x, y, w, h), border_radius=3)
    fill = max(0, int(w * pct))
    if fill:
        pygame.draw.rect(surf, color, (x, y, fill, h), border_radius=3)
    pygame.draw.rect(surf, _BORDER_LT, (x, y, w, h), 1, border_radius=3)
    label = font.render(f"HP  {hp}/{max_hp}", True, _TEXT_BRIGHT)
    surf.blit(label, (x + w // 2 - label.get_width() // 2, y + h // 2 - label.get_height() // 2))


def _info_row(surf, fLabel, fValue, label, value, color, x, y, w):
    _blit(surf, fLabel, label, _TEXT_DIM, x, y)
    vs = fValue.render(str(value), True, color)
    surf.blit(vs, (x + w - vs.get_width(), y))
    y += fValue.get_linesize() + 3
    pygame.draw.line(surf, _BORDER, (x, y), (x + w, y), 1)
    return y + 3


def render_party_menu(game):
    surf = game.inventory_ui_surface
    surf.fill((0, 0, 0, 0))
    SW, SH = surf.get_width(), surf.get_height()
    PAD = 14

    fHdr = _f(20, bold=True)
    fSec = _f(18, bold=True)
    fN   = _f(16)
    fSm  = _f(14)
    fBig = _f(16, bold=True)

    game._party_card_rects = {}
    game._party_slot_rects = {}
    game._party_gear_rects = {}
    game._party_order_rects = {}

    followers = game.following_npcs()
    sel = game.selected_party_index
    selected = followers[sel] if 0 <= sel < len(followers) else None
    companion = selected if isinstance(selected, CombatCompanion) else None

    pygame.draw.rect(surf, _BG, (0, 0, SW, SH))
    pygame.draw.rect(surf, _BORDER, (PAD, PAD, SW - PAD * 2, SH - PAD * 2), 1, border_radius=4)

    title_rect = pygame.Rect(PAD, PAD, SW - PAD * 2, 36)
    pygame.draw.rect(surf, _BG_PANEL, title_rect)
    pygame.draw.rect(surf, _ACCENT_GOLD, title_rect, 1)
    _blit_center(surf, fHdr, "PARTY", _GOLD, SW // 2, PAD + 8)

    hint = fSm.render("A/D follower | W/S gear | Enter equip | 1-6 unequip | click orders | G close",
                      True, _TEXT_DIM)
    surf.blit(hint, (SW // 2 - hint.get_width() // 2, SH - PAD - hint.get_height()))

    content_y = PAD + 44
    content_h = SH - content_y - PAD - hint.get_height() - 8
    col_w     = (SW - PAD * 6) // 3
    col1_x    = int(PAD * 2.15)
    col2_x    = col1_x + col_w + PAD
    col3_x    = col2_x + col_w + PAD

    for cx in (col1_x, col2_x, col3_x):
        r = pygame.Rect(cx - 6, content_y, col_w + 8, content_h)
        pygame.draw.rect(surf, _BG_PANEL, r, border_radius=4)
        pygame.draw.rect(surf, _BORDER, r, 1, border_radius=4)
    panel_bottom = content_y + content_h

    # ── Column 1: All active followers ─────────────────────────────────
    y1 = content_y + 8
    y1 = _section_label(surf, fSec, "FOLLOWING", col1_x, y1, col_w)
    CARD_H = 64
    card_step = CARD_H + 6
    order_panel_h = 116
    order_panel_y = panel_bottom - order_panel_h
    visible_count = max(1, (order_panel_y - 8 - y1 + 6) // card_step)
    first_visible = max(0, min(sel - visible_count + 1, len(followers) - visible_count))
    for i in range(first_visible, min(len(followers), first_visible + visible_count)):
        member = followers[i]
        rect = pygame.Rect(col1_x, y1, col_w, CARD_H)
        pygame.draw.rect(surf, _BG_SELECTED if i == sel else _BG_SLOT, rect, border_radius=5)
        pygame.draw.rect(surf, _GLOW_SEL if i == sel else _BORDER, rect, 2 if i == sel else 1, border_radius=5)
        surf.blit(_get_sprite(member.char, 40), (rect.x + 6, rect.y + 6))
        _blit(surf, fSm, member.name, member.color, rect.x + 54, rect.y + 6)
        if isinstance(member, CombatCompanion):
            subtitle = f"Lv {member.level} {member.companion_class.name}"
        elif member in game.companions:
            subtitle = "Escort"
        elif getattr(member, "has_been_freed", False):
            subtitle = "Dungeon NPC"
        else:
            subtitle = "Summon"
        _blit(surf, fSm, subtitle, _TEXT_DIM, rect.x + 54, rect.y + 24)
        _draw_hp_bar(surf, fSm, rect.x + 54, rect.y + 42, rect.w - 62, 14,
                     member.hp, member.max_hp, getattr(member, "is_downed", False))
        game._party_card_rects[i] = rect
        y1 += card_step
    if not followers:
        _blit(surf, fSm, "No followers currently.", _TEXT_DIM, col1_x, y1)
        y1 += fSm.get_linesize() + 6

    order_title_y = order_panel_y + 4
    _section_label(surf, fSec, "STANCE / DISMISS", col1_x, order_title_y, col_w)
    if companion is None:
        _blit_wrap(
            surf, fSm, "Select a combat companion to give orders.",
            _TEXT_DIM, col1_x, order_title_y + fSec.get_linesize() + 12, col_w,
        )
    elif getattr(companion, "is_downed", False):
        _blit(surf, fSm, "This companion is downed.", _RED,
              col1_x, order_title_y + fSec.get_linesize() + 12)
    else:
        order_options = [
            ("Focus weakest", CompanionStance.WEAKEST, (255, 180, 180)),
            ("Focus nearest", CompanionStance.NEAREST, (255, 220, 150)),
            ("Focus farthest", CompanionStance.FARTHEST, (200, 200, 255)),
            ("Protect me", CompanionStance.PROTECT, (160, 220, 160)),
            ("Hold fire", CompanionStance.PASSIVE, (180, 180, 180)),
            ("Dismiss", None, (255, 140, 140)),
        ]
        button_gap = 4
        button_w = (col_w - button_gap) // 2
        button_h = 22
        options_y = order_title_y + fSec.get_linesize() + 10
        for index, (label, stance, color) in enumerate(order_options):
            row, column = divmod(index, 2)
            rect = pygame.Rect(
                col1_x + column * (button_w + button_gap),
                options_y + row * (button_h + 4),
                button_w,
                button_h,
            )
            active = stance is not None and companion.stance == stance
            pygame.draw.rect(surf, _BG_SELECTED if active else _BG_SLOT, rect, border_radius=3)
            pygame.draw.rect(surf, _GLOW_SEL if active else _BORDER, rect, 1, border_radius=3)
            _blit_center(surf, fSm, label, color if active else _TEXT_NORMAL,
                         rect.centerx, rect.y + 3)
            game._party_order_rects[index] = rect

    # ── Column 2: Companion sheet ────────────────────────────────────────
    y2 = content_y + 8
    if selected is None:
        y2 = _section_label(surf, fSec, "FOLLOWER", col2_x, y2, col_w)
        _blit_wrap(surf, fSm, "No follower selected.", _TEXT_DIM, col2_x, y2, col_w)
    elif companion is None:
        y2 = _section_label(surf, fSec, "FOLLOWER", col2_x, y2, col_w)
        if selected in game.companions:
            follower_type = "Escort"
        elif getattr(selected, "has_been_freed", False):
            follower_type = "Dungeon NPC"
        else:
            follower_type = "Summon"
        y2 = _info_row(surf, fSm, fN, "Name", selected.name, selected.color, col2_x, y2, col_w)
        y2 = _info_row(surf, fSm, fN, "Type", follower_type, _TEXT_BRIGHT, col2_x, y2, col_w)
        if follower_type == "Escort":
            status = "Escorting to an inn"
        elif follower_type == "Dungeon NPC":
            status = "Following to the dungeon exit"
        elif getattr(selected, "duration", 0):
            status = f"{selected.turns_left} turns remaining"
        else:
            status = "Following"
        y2 = _info_row(surf, fSm, fN, "Status", status, _TEXT_BRIGHT, col2_x, y2, col_w)
        y2 += 6
        _draw_hp_bar(surf, fSm, col2_x, y2, col_w, 14, selected.hp, selected.max_hp)
    else:
        downed = getattr(companion, "is_downed", False)
        y2 = _section_label(surf, fSec, "IDENTITY", col2_x, y2, col_w)
        next_xp = companion.get_next_level_xp_threshold()
        xp_text = f"{companion.current_xp}" if next_xp == float("inf") else f"{companion.current_xp} / {next_xp}"
        race_name = getattr(companion.race, "name", "Unknown")
        mood = companion.mood
        for label, value, color in [
            ("Name",  companion.name,                         companion.color),
            ("Class", companion.companion_class.name,         _TEXT_BRIGHT),
            ("Race",  race_name,                              _TEXT_BRIGHT),
            ("Level", companion.level,                        _TEXT_BRIGHT),
            ("XP",    xp_text,                                _TEXT_BRIGHT),
            ("Mood",  mood.capitalize(),                      _MOOD_COLORS.get(mood, _TEXT_NORMAL)),
        ]:
            y2 = _info_row(surf, fSm, fN, label, value, color, col2_x, y2, col_w)
        if downed:
            y2 = _info_row(surf, fSm, fN, "Status", "Downed", _RED, col2_x, y2, col_w)

        y2 += 6
        _draw_hp_bar(surf, fSm, col2_x, y2, col_w, 14, companion.hp, companion.max_hp, downed)
        y2 += 14 + 10

        y2 = _section_label(surf, fSec, "EQUIPMENT", col2_x, y2, col_w)
        EQ = 46
        ROW_GAP = 24
        ROW_STEP = EQ + ROW_GAP
        left_x = col2_x + 12
        right_x = col2_x + col_w - EQ - 12
        top_y = y2

        # Companion paper-doll: equipped items sit around the avatar.
        avatar_size = 82
        avatar_x = col2_x + (col_w - avatar_size) // 2
        avatar_y = top_y + ROW_STEP - (avatar_size - EQ) // 2
        avatar = _get_sprite(companion.char, avatar_size)
        surf.blit(avatar, (avatar_x, avatar_y))
        pygame.draw.rect(surf, _BORDER_LT,
                         (avatar_x - 4, avatar_y - 4, avatar_size + 8, avatar_size + 8),
                         1, border_radius=5)

        slot_positions = [
            ("weapon", "Weapon", left_x, top_y),
            ("helmet", "Helmet", right_x, top_y),
            ("off_hand", "Off-hand", left_x, top_y + ROW_STEP),
            ("armor", "Armor", right_x, top_y + ROW_STEP),
            ("focus", "Focus", left_x, top_y + ROW_STEP * 2),
            ("boots", "Boots", right_x, top_y + ROW_STEP * 2),
        ]
        for number, (slot_key, label, sx, sy) in enumerate(slot_positions, start=1):
            item = getattr(companion, CombatCompanion.EQUIPMENT_SLOTS[slot_key])
            _draw_equip_slot(surf, item, f"{number} {label}", sx, sy, EQ, fSm)
            if item is not None and companion.proficiency_penalty(item):
                _blit(surf, fBig, "!", _ORANGE, sx + 4, sy + 2)
            game._party_slot_rects[slot_key] = pygame.Rect(sx, sy, EQ, EQ)

        name_y = avatar_y + avatar_size + 6
        _blit_center(surf, fSm, companion.name, companion.color,
                     col2_x + col_w // 2, name_y)
        y2 = top_y + ROW_STEP * 2 + EQ + fSm.get_linesize() + 10

        y2 = _section_label(surf, fSec, "ABILITY SCORES", col2_x, y2, col_w)
        BOX, BOX_GAP = 52, 6
        bx0 = col2_x + (col_w - (3 * BOX + 2 * BOX_GAP)) // 2
        attrs = [
            ("STR", companion.strength), ("DEX", companion.dexterity), ("CON", companion.constitution),
            ("INT", companion.intelligence), ("WIS", companion.wisdom), ("CHA", companion.charisma),
        ]
        for idx, (label, score) in enumerate(attrs):
            row, col = divmod(idx, 3)
            _stat_box(surf, fBig, fSm, label, score, companion.get_ability_modifier(score),
                      bx0 + col * (BOX + BOX_GAP),
                      y2 + row * (BOX + fSm.get_linesize() + BOX_GAP + 6), BOX)
        y2 += 2 * (BOX + fSm.get_linesize() + BOX_GAP + 6) + 4

        y2 = _section_label(surf, fSec, "COMBAT", col2_x, y2, col_w)
        combat_rows = [
            ("Armor Class",       companion.armor_class),
            ("Initiative",        _signed(companion.get_ability_modifier(companion.dexterity))),
            ("Proficiency Bonus", _signed(companion.proficiency_bonus)),
            ("Attack Bonus",      _signed(companion.effective_attack_bonus)),
            ("Attack Power",      _signed(companion.attack_power)),
        ]
        for label, value in combat_rows:
            _blit(surf, fSm, label, _TEXT_DIM, col2_x, y2)
            vs = fN.render(str(value), True, _CYAN)
            surf.blit(vs, (col2_x + col_w - vs.get_width(), y2))
            y2 += fN.get_linesize() + 4
        penalties = [n for n in (companion.equip_note(getattr(companion, a))
                                 for a in CombatCompanion.EQUIPMENT_SLOTS.values()
                                 if getattr(companion, a) is not None) if n]
        for note in penalties:
            _blit(surf, fSm, note, _ORANGE, col2_x, y2)
            y2 += fSm.get_linesize() + 2

    # ── Column 3: Carried gear + detail ──────────────────────────────────
    y3 = content_y + 8
    y3 = _section_label(surf, fSec, "YOUR GEAR", col3_x, y3, col_w)
    gear = game.party_gear_items()
    gsel = game.selected_party_gear_index

    note_h = fSm.get_linesize() + 6
    detail_h = int(content_h * 0.42)
    detail_y = panel_bottom - 8 - note_h - detail_h
    ROW_H = 44
    visible = max(1, (detail_y - 8 - y3) // (ROW_H + 4))
    top = max(0, gsel - visible + 1)

    for row, idx in enumerate(range(top, min(len(gear), top + visible))):
        item = gear[idx]
        rect = pygame.Rect(col3_x, y3 + row * (ROW_H + 4), col_w, ROW_H)
        pygame.draw.rect(surf, _BG_SELECTED if idx == gsel else _BG_SLOT, rect, border_radius=5)
        pygame.draw.rect(surf, _GLOW_SEL if idx == gsel else _BORDER, rect, 2 if idx == gsel else 1, border_radius=5)
        surf.blit(_get_sprite(item.char, ROW_H - 10), (rect.x + 5, rect.y + 5))
        _blit(surf, fSm, item.name, item.color, rect.x + ROW_H + 4, rect.y + 5)
        label_color = _TEXT_DIM
        if companion is not None:
            if companion.check_equip(item)[0] is None:
                label_color = _RED
            elif companion.proficiency_penalty(item):
                label_color = _ORANGE
        _blit(surf, fSm, _item_type_label(item), label_color, rect.x + ROW_H + 4, rect.y + 5 + fSm.get_linesize())
        game._party_gear_rects[idx] = rect
    if not gear:
        _blit(surf, fSm, "Nothing equippable carried.", _TEXT_DIM, col3_x, y3)

    chosen = gear[gsel] if 0 <= gsel < len(gear) else None
    _draw_detail_card(surf, chosen, col3_x, detail_y, col_w, detail_h)
    if chosen is not None and companion is not None:
        slot, reason = companion.check_equip(chosen)
        note = companion.equip_note(chosen)
        if slot is None:
            text, color = f"Can't equip: {reason}", _RED
        elif note:
            text, color = note, _ORANGE
        else:
            text, color = "Enter to equip", _GREEN
        _blit_center(surf, fSm, text, color, col3_x + col_w // 2, detail_y + detail_h + 4)
    elif companion is None:
        _blit_center(surf, fSm, "Select a combat companion to equip gear.",
                     _TEXT_DIM, col3_x + col_w // 2, detail_y + detail_h + 4)