"""Reads the hero panel off a screenshot by comparing it with the game's own icons: no model, nothing made up.

The panel is the strip at the bottom of the screen with the clicked hero. Its abilities say whose it is (the name
over the portrait is gone while the hero is dead), its inventory says what they carry.
"""

import numpy as np
from PIL import Image

# Everything is measured on a 218 px high panel (the default zone at 2560x1440) and read at half of that.
HEIGHT = 109
# A zone the player marked by hand may be taller or shorter than the default one.
SCALES = (1.0, 0.95, 1.05, 0.9, 1.11, 0.85, 1.18, 0.8, 1.25)
SLOT = (40, 29)  # an inventory slot
PITCH = (44, 32)  # from one slot to the next
ROUND = (149, 37)  # the neutral slot, from the corner of the first one to its centre
# A hero by abilities. On real frames the right one scored 0.84-0.95 and a wrong one up to 0.79 (cosmetics, cooldown
# numbers, the grey of an enemy). Below it the clicked portrait or the printed name decides.
FOUND, SURE, EMPTY = 0.82, 0.8, 9.0
# A slot: taken outright from CLEAR, from LOW only well ahead of the next item.
CLEAR, LOW, LEAD = 0.72, 0.42, 0.07
SHORTLIST, BACKPACK = 40, 0.68
MANY = 16  # more heroes than a match has
# With all ten of the match known the right one may look much weaker (cosmetics, the grey of an enemy): then the lead
# over the next one tells. Real frames: the right one 0.65-0.75 led by 0.15 and more, a wrong one never by 0.07.
NEAR, AHEAD = 0.65, 0.12
# A panel seen before in this match: the same hero scored 0.8 and more, another one 0.64 at most.
SEEN, SEEN_AHEAD = 0.75, 0.1
# The empty neutral slot holds a grey picture of a chest.
ROUND_FOUND, ROUND_COLOUR = 0.7, 8.0


def pixels(picture, size=None):
    picture = picture.convert("RGB")
    return np.asarray(picture.resize(size, Image.LANCZOS) if size else picture, np.float32)


def grey(a):
    return np.repeat(a @ np.float32([0.299, 0.587, 0.114])[:, None], 3, -1)


def normal(templates):
    """Zero mean per channel and unit length, so that a dot product with a normalised window is their correlation."""
    out = templates - templates.mean((-3, -2), keepdims=True)
    return out / np.maximum(np.sqrt((out**2).sum((-3, -2, -1), keepdims=True)), 1e-6)


def search(region, templates):
    """How well each template (n, h, w, c) fits at every place of the region: (n, rows, columns)."""
    height, width, _ = region.shape
    n, h, w, _ = templates.shape
    if height < h or width < w:  # an area drawn too narrow in the program's settings: nothing fits it
        return np.zeros((n, 1, 1), np.float32)
    shape = (height + h, width + w)

    def windows(a):
        s = np.pad(a.cumsum(0).cumsum(1), ((1, 0), (1, 0), (0, 0)))
        return s[h:, w:] - s[:-h, w:] - s[h:, :-w] + s[:-h, :-w]

    spread = (windows(region.astype(np.float64) ** 2) - windows(region.astype(np.float64)) ** 2 / (h * w)).sum(-1)
    below = np.sqrt(np.maximum(spread, h * w))  # flat places fit nothing
    seen = np.fft.rfft2(region, shape, axes=(0, 1))
    out = np.empty((n, height - h + 1, width - w + 1), np.float32)
    for i, one in enumerate(normal(templates)):
        flipped = np.fft.rfft2(one[::-1, ::-1], shape, axes=(0, 1))
        above = np.fft.irfft2(seen * flipped, shape, axes=(0, 1))[h - 1 : height, w - 1 : width].sum(-1)
        out[i] = above / below
    return out


def edges(a):
    """How the brightness changes: it survives the shade and the number a cooldown puts over an icon."""
    light = a.mean(-1)
    return np.stack([np.diff(light, axis=-1)[..., :-1, :], np.diff(light, axis=-2)[..., :, :-1]], -1)


def parts(views, templates, keep=5, columns=4, rows=3):
    """The correlation of each view with each template by the parts that agree best: (views, templates).

    A cooldown darkens a part of an icon and writes a number on it, a charge count sits in a corner: the other
    parts still tell the item.
    """
    h, w = templates.shape[1:3]
    scores = []
    for row in range(rows):
        for column in range(columns):
            part = (slice(None), slice(h * row // rows, h * (row + 1) // rows), slice(w * column // columns, w * (column + 1) // columns))
            a, b = normal(views[part]), normal(templates[part])
            scores.append(a.reshape(len(a), -1) @ b.reshape(len(b), -1).T)
    return np.sort(np.stack(scores), axis=0)[-keep:].mean(0)


def compare(cell, templates):
    """How well each template fits near the middle of the cell: by colour and by edges, half each."""
    h, w = templates.shape[1:3]
    views = np.lib.stride_tricks.sliding_window_view(cell, (h, w), axis=(0, 1))
    views = views.reshape(-1, 3, h, w).transpose(0, 2, 3, 1)
    # The detailed comparison costs too much for every icon: only those a rough look does not rule out.
    rough = [(normal(a).reshape(len(a), -1) @ normal(b).reshape(len(b), -1).T).max(0) for a, b in ((views, templates), (edges(views), edges(templates)))]
    near = np.unique(np.concatenate([r.argsort()[-SHORTLIST:] for r in rough]))
    out = np.zeros(len(templates), np.float32)
    out[near] = ((parts(views, templates[near]) + parts(edges(views), edges(templates[near]), keep=6)) / 2).max(0)
    return out


class Icons:
    """The item icons ready to compare: {key: picture}."""

    def __init__(self, items, neutral):
        self.keys = [k for k in items if not k.startswith(("enhancement_", "furion_", "ofrenda")) and not k.endswith("_roshan")]
        whole = np.stack([pixels(items[k], SLOT) for k in self.keys])
        self.whole = whole
        self.shades = grey(whole)[..., :1]  # the slots are first looked for without colour
        self.short = grey(whole[:, 5:26])  # the backpack shows the middle of an icon, without colour
        self.neutral = [k for k in self.keys if k in neutral]
        self.round = {}
        for size in (26, 28, 30):
            squares = []
            for k in self.neutral:
                picture = items[k]
                side = picture.height
                left = (picture.width - side) // 2
                squares.append(pixels(picture.crop((left, 0, left + side, side)), (size, size)))
            y, x = np.mgrid[:size, :size] - (size - 1) / 2
            inside = (x * x + y * y <= (size / 2 - 1) ** 2)[None, :, :, None]
            self.round[size] = np.stack(squares) if squares else np.empty((0, size, size, 3), np.float32), inside


def cut(region, left, top, width, height):
    """A part of the region, or None when it sticks out."""
    if left < 0 or top < 0 or left + width > region.shape[1] or top + height > region.shape[0]:
        return None
    return region[top : top + height, left : left + width]


def slot(region, icons, x, y, row):
    """(item, how sure) for the slot at x, y."""
    templates = icons.short if row == 2 else icons.whole
    drop, m = (3, 2) if row == 2 else (0, 3)
    cell = cut(region, x - m, y + drop - m, SLOT[0] + 2 * m, templates.shape[1] + 2 * m)
    if cell is None or cell[m:-m, m:-m].std() < (14.0 if row == 2 else EMPTY):
        return None, 0.0
    if row == 2:
        cell = grey(cell)
    scores = compare(cell, templates)
    order = scores.argsort()
    best, second = float(scores[order[-1]]), float(scores[order[-2]])
    # The backpack is small and grey: better to miss an idle item than to make one up.
    if best >= CLEAR or (best >= (BACKPACK if row == 2 else LOW) and best - second >= LEAD):
        return icons.keys[order[-1]], best
    return None, best


def neutral(region, icons, x, y):
    best = (None, 0.0)
    for size, (templates, inside) in icons.round.items():
        cell = cut(region, x + ROUND[0] - size // 2 - 3, y + ROUND[1] - size // 2 - 3, size + 6, size + 6)
        if cell is None or not len(templates):
            continue
        views = np.lib.stride_tricks.sliding_window_view(cell, (size, size), axis=(0, 1))
        views = views.reshape(-1, 3, size, size).transpose(0, 2, 3, 1)

        def round_only(a):
            a = a - (a * inside).sum((1, 2), keepdims=True) / inside.sum()
            a = (a * inside).reshape(len(a), -1)
            return a / np.maximum(np.linalg.norm(a, axis=1, keepdims=True), 1e-6)

        scores = (round_only(views) @ round_only(templates).T).max(0)
        i = int(scores.argmax())
        if scores[i] > best[1]:
            best = (icons.neutral[i], float(scores[i]))
    middle = cut(region, x + ROUND[0] - 9, y + ROUND[1] - 9, 19, 19)
    grey_only = middle is None or (middle.max(-1) - middle.min(-1)).mean() < ROUND_COLOUR
    return best if best[1] >= ROUND_FOUND and not grey_only else (None, best[1])


def inventory(picture, icons):
    """What is in the slots: (item keys, the scale of the panel), or (None, None) without an inventory in sight."""
    found = None
    for scale in SCALES:
        height = round(HEIGHT * scale)
        region = pixels(picture, (round(picture.width * height / picture.height), height))
        start = region.shape[1] * 55 // 100
        scores = search(grey(region[:, start:])[..., :1], icons.shades)
        hits = []
        for n in range(len(scores)):
            y, x = np.unravel_index(scores[n].argmax(), scores[n].shape)
            if scores[n, y, x] >= SURE:
                hits.append((float(scores[n, y, x]), int(x) + start, int(y)))
        total = sum(score for score, *_ in hits)
        if hits and (not found or total > found[0]):
            found = total, region, hits, scale
        if len(hits) >= 2 or (hits and max(hits)[0] >= 0.88):
            break
    if not found:
        return None, None
    _, region, hits, scale = found
    hits.sort(reverse=True)

    def place(x, y, ox, oy):
        column, row = round((x - ox) / PITCH[0]), round((y - oy) / PITCH[1])
        return 0 <= column < 3 and 0 <= row < 3 and abs(x - ox - column * PITCH[0]) <= 3 and abs(y - oy - row * PITCH[1]) <= 3

    known, best = {}, None

    def at(x, y, row):
        if (x, y, row) not in known:
            known[x, y, row] = slot(region, icons, x, y, row)
        return known[x, y, row]

    # A sure hit is in one of nine slots; the right one puts the other slots where there are items. Not only the
    # surest: the round slot to the right can look like a square icon too.
    for _, bx, by in hits[:3]:
        for row in range(3):
            for column in range(3):
                ox, oy = bx - column * PITCH[0], by - row * PITCH[1]
                # What lies to the right of the grid is the round slot and says nothing against the place.
                if ox < 0 or oy < 0 or not all(
                    place(x, y, ox, oy) for score, x, y in hits if score >= 0.85 and x - ox <= 2 * PITCH[0] + 20
                ):
                    continue
                # The place is judged by the six slots in use and the round one: the backpack is nearly empty and grey.
                got = [at(ox + c * PITCH[0], oy + r * PITCH[1], r) for r in range(2) for c in range(3)]
                round_one = neutral(region, icons, ox, oy)
                total = sum(score for name, score in got if name) + (2 * round_one[1] if round_one[0] else 0)
                if not best or total > best[0]:
                    best = total, ox, oy, got, round_one
    if not best:
        return None, None
    _, ox, oy, got, round_one = best
    got += [at(ox + c * PITCH[0], oy + 2 * PITCH[1], 2) for c in range(3)]
    return [name for name, _ in [*got, round_one] if name], scale


class Abilities:
    """The ability icons of the heroes that may be on the picture: {hero: [pictures]}."""

    SIZES = (34, 36, 32, 38, 30)  # the likeliest first: a sure answer ends the search

    def __init__(self, heroes, sizes=SIZES):
        self.heroes = heroes
        self.owner = [hero for hero, pictures in heroes.items() for _ in pictures]
        grey_ones = [p.convert("L") for hero in heroes.values() for p in hero]
        self.sized = {s: np.stack([pixels(p, (s, s)) for p in grey_ones]) for s in sizes} if grey_ones else {}


def middle(picture, scale, shrink=1):
    """The part of the panel with the abilities, in grey."""
    height = round(HEIGHT * scale) // shrink
    region = pixels(picture.convert("L"), (round(picture.width * height / picture.height), height))
    return region[: height * 55 // 100, region.shape[1] * 30 // 100 : region.shape[1] * 75 // 100]


def look(picture, scale=None):
    """The ability row as it is drawn now: in one match a hero looks the same every time it is clicked."""
    region = middle(picture, scale or 1.0)[..., 0]
    height, width = region.shape
    row = region[height * 15 // 100 : height * 85 // 100, width * 20 // 100 : width * 75 // 100]
    return np.asarray(Image.fromarray(row.astype(np.uint8)).resize((156, 42)), np.float32)[None, ..., None]


def recall(row, seen):
    """The hero whose remembered row this is, or None. seen is {hero: row}."""
    scores = sorted(((float(parts(row, one, keep=7, columns=6, rows=2)[0, 0]), hero) for hero, one in list(seen.items())), reverse=True)
    if not scores:
        return None
    (score, hero), next_one = scores[0], scores[1][0] if len(scores) > 1 else 0.0
    return hero if score >= SEEN and score - next_one >= SEEN_AHEAD else None


def ranked(region, templates, owners):
    """Heroes by how well their best three icons are found, each in its own place, the best first: [(score, hero)].

    Places apart: a hero with many icons (Invoker) otherwise wins on three that fit one spot of another's panel.
    """
    fits = search(region, templates)
    per = {}
    for hero, one in zip(owners, fits):
        at = int(one.argmax())
        per.setdefault(hero, []).append((float(one.flat[at]), at % fits.shape[2]))
    out = []
    for hero, found in per.items():
        taken = []
        for fit, x in sorted(found, reverse=True):
            if len(taken) < 3 and all(abs(x - other) > 0.7 * templates.shape[1] for _, other in taken):
                taken.append((fit, x))
        out.append((sum(fit for fit, _ in taken) / 3, hero))
    return sorted(out, reverse=True)


def owner(picture, abilities, scale=None):
    """(hero, how sure) by the ability icons in the middle of the panel; (None, 0) when unclear.

    In grey: the icons of another side's hero and of a dead one are drawn without colour.
    """
    if not abilities.sized:
        return None, 0.0
    # The inventory tells the scale. Without it several are tried, which costs seconds when no hero fits.
    scales = [scale] if scale else [1.0, 0.95, 1.05, 0.9, 1.11]
    if len(abilities.heroes) > MANY:  # every hero there is: a rough look at half the size picks who to try
        small = np.stack([pixels(p.convert("L"), (17, 17)) for hero in abilities.heroes.values() for p in hero])
        near = ranked(middle(picture, 1.0, 2), small, abilities.owner)[:SHORTLIST // 4]
        abilities = Abilities({hero: abilities.heroes[hero] for _, hero in near})
    best = (None, 0.0, 0.0)

    def sure():
        return best[1] >= FOUND and best[2] >= 0.1

    for scale in scales:
        region = middle(picture, scale)
        for templates in abilities.sized.values():
            found = ranked(region, templates, abilities.owner)
            if found[0][0] > best[1]:
                best = found[0][1], found[0][0], found[0][0] - (found[1][0] if len(found) > 1 else 0)
            if sure():
                break
        if sure():
            break
    hero, score, lead = best
    whole_match = len(abilities.heroes) == 10
    found = score >= FOUND and lead >= LEAD or whole_match and score >= NEAR and lead >= AHEAD
    return (hero, score) if found else (None, score)
