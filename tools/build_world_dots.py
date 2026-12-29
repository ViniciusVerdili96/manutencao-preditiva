"""Gera `preditiva/assets/world_dots.npz`, os pontos dos continentes usados no globo.

Uso: python tools/build_world_dots.py ne_110m_admin_0_countries.geojson

Os países vêm do Natural Earth, que é de domínio público:
https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_admin_0_countries.geojson
"""

import argparse
import json
import math
from pathlib import Path

import numpy as np

DOT_SPACING_DEG = 1.4
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "preditiva" / "assets" / "world_dots.npz"


def create_sphere_grid(spacing_deg: float) -> tuple[np.ndarray, np.ndarray]:
    """Pontos igualmente espaçados na esfera: os paralelos têm menos pontos perto dos polos."""
    latitudes, longitudes = [], []
    for latitude in np.arange(-90 + spacing_deg / 2, 90, spacing_deg):
        count = max(1, round(360 * math.cos(math.radians(latitude)) / spacing_deg))
        latitudes.append(np.full(count, latitude))
        longitudes.append(np.linspace(-180, 180, count, endpoint=False))
    return np.concatenate(latitudes), np.concatenate(longitudes)


def find_points_in_polygon(
    latitudes: np.ndarray, longitudes: np.ndarray, rings: list[np.ndarray]
) -> np.ndarray:
    """Índices dos pontos dentro do polígono, pela regra par-ímpar (que também trata os buracos)."""
    outer_ring = rings[0]
    candidates = np.flatnonzero(
        (longitudes >= outer_ring[:, 0].min())
        & (longitudes <= outer_ring[:, 0].max())
        & (latitudes >= outer_ring[:, 1].min())
        & (latitudes <= outer_ring[:, 1].max())
    )
    lat = latitudes[candidates, np.newaxis]
    lon = longitudes[candidates, np.newaxis]

    inside = np.zeros(len(candidates), dtype=bool)
    for ring in rings:
        x0, y0 = ring[:-1, 0], ring[:-1, 1]
        x1, y1 = ring[1:, 0], ring[1:, 1]
        with np.errstate(divide="ignore", invalid="ignore"):
            crossing_x = x0 + (x1 - x0) * (lat - y0) / (y1 - y0)
        crossings = ((y0 > lat) != (y1 > lat)) & (lon < crossing_x)
        inside ^= np.logical_xor.reduce(crossings, axis=1)
    return candidates[inside]


def iterate_polygons(geometry: dict):
    polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    for polygon in polygons:
        yield [np.array(ring, dtype=float)[:, :2] for ring in polygon]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("countries_geojson", type=Path)
    arguments = parser.parse_args()

    features = json.loads(arguments.countries_geojson.read_text(encoding="utf-8"))["features"]
    latitudes, longitudes = create_sphere_grid(DOT_SPACING_DEG)

    country_codes = sorted({feature["properties"]["ADM0_A3"] for feature in features})
    country_of_point = np.full(len(latitudes), -1, dtype=int)
    for feature in features:
        country = country_codes.index(feature["properties"]["ADM0_A3"])
        for rings in iterate_polygons(feature["geometry"]):
            country_of_point[find_points_in_polygon(latitudes, longitudes, rings)] = country

    on_land = country_of_point >= 0
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        OUTPUT_PATH,
        latitude_deg=latitudes[on_land].astype(np.float32),
        longitude_deg=longitudes[on_land].astype(np.float32),
        country_index=country_of_point[on_land].astype(np.uint8),
        country_codes=np.array(country_codes),
    )
    print(f"{on_land.sum()} pontos em {len(country_codes)} países, de {len(latitudes)} na esfera")


if __name__ == "__main__":
    main()
