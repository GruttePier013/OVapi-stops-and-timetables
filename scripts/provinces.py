"""Make custom_components/ovapi_bus_departures/provinces.json from the neighbourhood map of CBS and Kadaster.

Usage: python scripts/provinces.py buurt_2024.geojson provincie_2024.geojson (needs shapely)
Both files: https://github.com/cartomap/nl (branch gh-pages, folder wgs84); data: CBS and Kadaster, CC BY 4.0.

The province map itself is too coarse: near a border it puts stops on the wrong side. The neighbourhoods joined
together are exact enough and still small.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from shapely.geometry import shape
from shapely.ops import unary_union

TARGET = Path(__file__).parents[1] / "custom_components" / "ovapi_bus_departures" / "provinces.json"
TOLERANCE = 0.0003  # degrees, about 25 m


def main(neighbourhoods: str, provinces: str) -> None:
    def features(path):
        return [f for f in json.loads(Path(path).read_text(encoding="utf-8"))["features"] if f["geometry"]]

    coarse = {f["properties"]["statnaam"]: shape(f["geometry"]).buffer(0) for f in features(provinces)}
    towns = defaultdict(list)
    for feature in features(neighbourhoods):
        area = shape(feature["geometry"]).buffer(0)
        point = area.representative_point()
        towns[feature["properties"]["gm_code"]].append((min(coarse, key=lambda n: coarse[n].distance(point)), area))
    parts = defaultdict(list)
    for areas in towns.values():  # a municipality lies in one province
        weight = Counter()
        for name, area in areas:
            weight[name] += area.area
        parts[weight.most_common(1)[0][0]] += [area for _name, area in areas]
    result = {}
    for name in sorted(parts):
        joined = unary_union(parts[name]).simplify(TOLERANCE)
        polygons = getattr(joined, "geoms", [joined])
        result[name] = [[[round(x, 4), round(y, 4)] for x, y in p.exterior.coords] for p in polygons]
    TARGET.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:])
