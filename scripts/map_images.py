"""Draw docs/images/map_<status>.png: made-up places in the colours of the dark Home Assistant map, one per marker.

Nothing here is a real place: no map data, so no street names and nobody's stop. Needs Pillow and Shapely.
"""
from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

ROOT = Path(__file__).parent.parent
MARKERS = ROOT / "custom_components/ovapi_bus_departures/static"
OUT = ROOT / "docs/images"
SIZE, SCALE = (440, 260), 2  # shown at this size; drawn twice as big for sharp screens
LOW = ("no_info", "closed")
LAND, HOUSE, EDGE = "#1d2034", "#21243c", "#191b2c"
ROAD, MAIN, PATH, RAIL = "#2b3052", "#34395f", "#232842", "#3a3f63"
GREEN, WOOD, WATER = "#254948", "#213b39", "#17324a"


def curve(*points: tuple[float, float]) -> LineString:
    """A smooth line through the points (Chaikin)."""
    line = list(points)
    for _ in range(3):
        cut = [line[0]]
        for (ax, ay), (bx, by) in zip(line, line[1:], strict=False):
            cut += [(ax * 0.75 + bx * 0.25, ay * 0.75 + by * 0.25), (ax * 0.25 + bx * 0.75, ay * 0.25 + by * 0.75)]
        line = [*cut, line[-1]]
    return LineString(line)


# (kind, shape or line, width); the stop lies in the middle of the picture
PLACES = {
    "live": [  # a town with a canal
        (WATER, curve((-20, 60), (120, 40), (250, 70), (460, 30)), 26),
        (WATER, curve((330, -20), (320, 60), (350, 160), (330, 290)), 20),
        (GREEN, Polygon([(40, 170), (110, 160), (125, 215), (60, 235)]), 0),
        (MAIN, curve((-20, 150), (120, 135), (220, 130), (460, 105)), 11),
        (ROAD, curve((-20, 95), (120, 78), (250, 105), (460, 66)), 6), (ROAD, curve((80, -20), (100, 130), (90, 290)), 6),
        (ROAD, curve((220, -20), (215, 130), (240, 290)), 7), (ROAD, curve((-20, 210), (150, 195), (300, 205), (460, 185)), 6),
        (ROAD, curve((400, -20), (395, 120), (415, 290)), 6), (ROAD, curve((160, 80), (155, 200)), 5),
        (ROAD, curve((285, 90), (290, 210)), 5), (ROAD, curve((370, 110), (365, 290)), 5),
        (ROAD, curve((-20, 250), (200, 240), (460, 235)), 5), (ROAD, curve((-20, 20), (200, 5), (460, -8)), 5),
    ],
    "timetable": [  # near a station
        (GREEN, Polygon([(290, 160), (420, 150), (460, 200), (460, 270), (300, 260)]), 0),
        (RAIL, LineString([(-20, 36), (460, 8)]), 3), (RAIL, LineString([(-20, 46), (460, 18)]), 3),
        (RAIL, LineString([(-20, 56), (460, 28)]), 3),
        (MAIN, curve((-20, 235), (90, 190), (220, 130), (300, 80), (460, 60)), 11),
        (ROAD, curve((220, 130), (260, 200), (280, 290)), 7), (ROAD, curve((90, 60), (110, 180), (150, 290)), 6),
        (ROAD, curve((-20, 120), (100, 118), (222, 128)), 6), (ROAD, curve((350, 60), (360, 130), (460, 140)), 6),
        (ROAD, curve((170, 70), (180, 155)), 5), (ROAD, curve((-20, 85), (170, 76), (300, 78)), 5),
        (ROAD, curve((30, 85), (45, 210)), 5), (ROAD, curve((130, 230), (268, 222)), 5),
        (PATH, curve((280, 250), (350, 200), (460, 190)), 3),
    ],
    "no_info": [  # a quiet road through the fields
        (WOOD, Polygon([(-10, -10), (460, -10), (460, 270), (-10, 270)]), 0),
        (GREEN, Polygon([(-10, 150), (150, 140), (225, 170), (190, 270), (-10, 270)]), 0),
        (GREEN, Polygon([(260, -10), (460, -10), (460, 70), (300, 90)]), 0),
        (LAND, curve((-20, 105), (130, 110), (220, 130), (330, 165), (460, 190)), 26),
        (LAND, curve((220, 130), (180, 60), (90, -20)), 18),
        (WATER, curve((-20, 210), (120, 205), (260, 235), (460, 240)), 5),
        (ROAD, curve((-20, 105), (130, 110), (220, 130), (330, 165), (460, 190)), 9),
        (ROAD, curve((220, 130), (180, 60), (90, -20)), 6), (PATH, curve((330, 165), (350, 80), (420, -20)), 4),
    ],
    "closed": [  # a village at the edge of the woods
        (WOOD, Polygon([(300, 130), (460, 90), (460, 270), (270, 270), (285, 200)]), 0),
        (GREEN, Polygon([(120, 28), (165, 22), (172, 70), (128, 78)]), 0),
        (MAIN, curve((190, -20), (205, 60), (220, 130), (235, 200), (245, 290)), 9),
        (ROAD, curve((-20, 100), (100, 110), (218, 125)), 6), (ROAD, curve((225, 150), (330, 140), (460, 60)), 6),
        (ROAD, curve((-20, 190), (110, 185), (236, 205)), 6), (ROAD, curve((60, 105), (75, 187)), 5),
        (ROAD, curve((140, 112), (150, 190)), 5), (ROAD, curve((205, 55), (300, 45), (390, -20)), 6),
        (ROAD, curve((300, 45), (330, 140)), 5), (ROAD, curve((-20, 30), (110, 20), (196, 15)), 5),
        (ROAD, curve((95, 20), (100, 110)), 5), (ROAD, curve((30, 187), (50, 290)), 5),
        (PATH, curve((330, 140), (350, 200), (460, 230)), 3),
    ],
}


def houses(place: list, rng: random.Random) -> list[Polygon]:
    """Rows of houses along the streets, not on anything else."""
    taken = unary_union([shape.buffer(width / 2 + 2.5) if width else shape for _color, shape, width in place])
    built: list[Polygon] = []
    for color, line, width in place:
        if color not in (ROAD, MAIN):
            continue
        for side in (-1, 1):
            at = rng.uniform(2, 10)
            while at < line.length:
                a, b = line.interpolate(at), line.interpolate(at + 1)
                angle = math.atan2(b.y - a.y, b.x - a.x)
                wide, deep = rng.uniform(8, 17), rng.uniform(8, 13)
                away = width / 2 + 6 + deep / 2
                x, y = a.x - math.sin(angle) * away * side, a.y + math.cos(angle) * away * side
                house = translate(rotate(box(-wide / 2, -deep / 2, wide / 2, deep / 2), math.degrees(angle), origin=(0, 0)), x, y)
                if not house.intersects(taken) and not any(house.distance(other) < 1.6 for other in built[-160:]):
                    built.append(house)
                at += wide + rng.uniform(2.5, 6)
    return built


def draw(status: str) -> Image.Image:
    zoom = SCALE * 2  # drawn bigger and scaled down: smooth edges
    image = Image.new("RGB", (SIZE[0] * zoom, SIZE[1] * zoom), LAND)
    pen = ImageDraw.Draw(image)

    def fill(shape, color: str) -> None:
        for part in getattr(shape, "geoms", [shape]):
            if not part.is_empty:
                pen.polygon([(x * zoom, y * zoom) for x, y in part.exterior.coords], fill=color)

    place = PLACES[status]
    roads = [(c, s, w) for c, s, w in place if c in (PATH, ROAD, MAIN)]
    for color, shape, width in place:
        if (color, shape, width) not in roads:
            fill(shape.buffer(width / 2) if width else shape, color)
    if status != "no_info":
        for house in houses(place, random.Random(status)):
            fill(house.buffer(0.5), EDGE)
            fill(house, HOUSE)
    for order in (PATH, ROAD, MAIN):
        for color, line, width in roads:
            if color == order:
                fill(line.buffer(width / 2 + 0.7), EDGE)
    for order in (PATH, ROAD, MAIN):
        for color, line, width in roads:
            if color == order:
                fill(line.buffer(width / 2), color)
    image = image.resize((SIZE[0] * SCALE, SIZE[1] * SCALE), Image.Resampling.LANCZOS)

    side = 64 * SCALE
    marker = Image.open(MARKERS / f"stop_{status}.png").convert("RGB").resize((side, side), Image.Resampling.LANCZOS)
    mask = Image.new("L", (side * 4, side * 4))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, side * 4 - 1, side * 4 - 1), 14 * SCALE * 4, fill=255)
    image.paste(marker, ((image.width - side) // 2, (image.height - side) // 2), mask.resize((side, side), Image.Resampling.LANCZOS))
    if status in LOW:  # the exceptions get less room: only the middle of the picture
        image = image.crop((0, image.height // 4, image.width, image.height * 3 // 4))
    return image


if __name__ == "__main__":
    assert all(Point(220, 130).distance(unary_union([s for _c, s, _w in p])) < 40 for p in PLACES.values())
    OUT.mkdir(parents=True, exist_ok=True)
    for name in PLACES:
        draw(name).quantize(256, dither=Image.Dither.NONE).save(OUT / f"map_{name}.png", optimize=True)
