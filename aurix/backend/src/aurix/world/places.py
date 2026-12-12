"""Belgian cities and the towns around them, for the weather map in the console.

The overview shows the large cities; clicking one zooms in on the towns around it (e.g. Gent -> Zelzate, Eeklo).
Coordinates are town centres (WGS84), rounded to about 1 km.
"""

from __future__ import annotations

from typing import TypedDict


class Place(TypedDict):
    name: str
    lat: float
    lon: float


class Region(TypedDict):
    id: str
    name: str
    lat: float
    lon: float
    towns: list[Place]


def _p(name: str, lat: float, lon: float) -> Place:
    return {"name": name, "lat": lat, "lon": lon}


REGIONS: list[Region] = [
    {
        "id": "brugge",
        "name": "Brugge",
        "lat": 51.209,
        "lon": 3.225,
        "towns": [
            _p("Oostende", 51.216, 2.927),
            _p("Knokke-Heist", 51.350, 3.266),
            _p("Blankenberge", 51.313, 3.132),
            _p("Torhout", 51.065, 3.101),
            _p("Roeselare", 50.946, 3.123),
            _p("Tielt", 50.999, 3.327),
            _p("Kortrijk", 50.828, 3.265),
            _p("Ieper", 50.851, 2.885),
            _p("Diksmuide", 51.033, 2.864),
            _p("Veurne", 51.072, 2.662),
        ],
    },
    {
        "id": "gent",
        "name": "Gent",
        "lat": 51.054,
        "lon": 3.717,
        "towns": [
            _p("Zelzate", 51.200, 3.809),
            _p("Eeklo", 51.185, 3.565),
            _p("Lokeren", 51.104, 3.993),
            _p("Sint-Niklaas", 51.165, 4.143),
            _p("Wetteren", 51.005, 3.882),
            _p("Merelbeke", 50.995, 3.745),
            _p("Deinze", 50.984, 3.527),
            _p("Aalst", 50.938, 4.039),
            _p("Oudenaarde", 50.845, 3.605),
            _p("Maldegem", 51.207, 3.444),
        ],
    },
    {
        "id": "antwerpen",
        "name": "Antwerpen",
        "lat": 51.219,
        "lon": 4.402,
        "towns": [
            _p("Kapellen", 51.313, 4.436),
            _p("Brasschaat", 51.291, 4.492),
            _p("Beveren", 51.212, 4.256),
            _p("Boom", 51.088, 4.367),
            _p("Mechelen", 51.025, 4.477),
            _p("Lier", 51.131, 4.570),
            _p("Herentals", 51.177, 4.836),
            _p("Turnhout", 51.322, 4.945),
            _p("Geel", 51.162, 4.990),
        ],
    },
    {
        "id": "brussel",
        "name": "Brussel",
        "lat": 50.847,
        "lon": 4.357,
        "towns": [
            _p("Vilvoorde", 50.928, 4.425),
            _p("Zaventem", 50.884, 4.473),
            _p("Leuven", 50.879, 4.701),
            _p("Asse", 50.910, 4.198),
            _p("Dilbeek", 50.848, 4.259),
            _p("Ninove", 50.828, 4.024),
            _p("Halle", 50.733, 4.235),
            _p("Waterloo", 50.715, 4.399),
            _p("Waver", 50.717, 4.601),
            _p("Tienen", 50.807, 4.938),
        ],
    },
    {
        "id": "hasselt",
        "name": "Hasselt",
        "lat": 50.931,
        "lon": 5.338,
        "towns": [
            _p("Genk", 50.965, 5.500),
            _p("Beringen", 51.049, 5.226),
            _p("Lommel", 51.231, 5.313),
            _p("Maaseik", 51.098, 5.786),
            _p("Diest", 50.989, 5.051),
            _p("Sint-Truiden", 50.816, 5.186),
            _p("Tongeren", 50.781, 5.464),
            _p("Bilzen", 50.873, 5.519),
            _p("Maasmechelen", 50.965, 5.694),
        ],
    },
    {
        "id": "luik",
        "name": "Luik",
        "lat": 50.633,
        "lon": 5.567,
        "towns": [
            _p("Herstal", 50.664, 5.627),
            _p("Seraing", 50.583, 5.500),
            _p("Verviers", 50.590, 5.863),
            _p("Eupen", 50.630, 6.031),
            _p("Spa", 50.492, 5.865),
            _p("Malmedy", 50.426, 6.028),
            _p("Hoei", 50.519, 5.240),
            _p("Borgworm", 50.697, 5.255),
            _p("Visé", 50.737, 5.692),
        ],
    },
    {
        "id": "namen",
        "name": "Namen",
        "lat": 50.467,
        "lon": 4.872,
        "towns": [
            _p("Gembloux", 50.561, 4.699),
            _p("Andenne", 50.488, 5.096),
            _p("Ciney", 50.296, 5.101),
            _p("Dinant", 50.261, 4.912),
            _p("Philippeville", 50.196, 4.543),
            _p("Charleroi", 50.411, 4.444),
            _p("La Louvière", 50.480, 4.187),
            _p("Bergen", 50.454, 3.952),
            _p("Doornik", 50.606, 3.388),
        ],
    },
    {
        "id": "aarlen",
        "name": "Aarlen",
        "lat": 49.683,
        "lon": 5.817,
        "towns": [
            _p("Bastenaken", 50.003, 5.719),
            _p("Marche-en-Famenne", 50.227, 5.344),
            _p("Durbuy", 50.353, 5.456),
            _p("La Roche-en-Ardenne", 50.183, 5.575),
            _p("Libramont", 49.920, 5.379),
            _p("Neufchâteau", 49.841, 5.435),
            _p("Bouillon", 49.794, 5.067),
            _p("Virton", 49.568, 5.532),
        ],
    },
]


def region(region_id: str) -> Region | None:
    return next((r for r in REGIONS if r["id"] == region_id), None)


# Zoomed out: large European cities (Dutch names where they are common).
EUROPE: list[Place] = [
    _p("Brussel", 50.847, 4.357),
    _p("Amsterdam", 52.370, 4.895),
    _p("Luxemburg", 49.611, 6.130),
    _p("Parijs", 48.857, 2.352),
    _p("Marseille", 43.296, 5.370),
    _p("Londen", 51.507, -0.128),
    _p("Edinburgh", 55.953, -3.189),
    _p("Dublin", 53.350, -6.260),
    _p("Reykjavik", 64.147, -21.942),
    _p("Lissabon", 38.722, -9.139),
    _p("Madrid", 40.417, -3.704),
    _p("Barcelona", 41.385, 2.173),
    _p("Rome", 41.903, 12.496),
    _p("Milaan", 45.464, 9.190),
    _p("Zürich", 47.377, 8.540),
    _p("München", 48.135, 11.582),
    _p("Berlijn", 52.520, 13.405),
    _p("Kopenhagen", 55.676, 12.568),
    _p("Oslo", 59.914, 10.752),
    _p("Stockholm", 59.329, 18.069),
    _p("Helsinki", 60.170, 24.938),
    _p("Riga", 56.950, 24.105),
    _p("Warschau", 52.230, 21.012),
    _p("Praag", 50.075, 14.438),
    _p("Wenen", 48.208, 16.373),
    _p("Boedapest", 47.498, 19.040),
    _p("Boekarest", 44.427, 26.103),
    _p("Athene", 37.984, 23.728),
    _p("Istanbul", 41.008, 28.978),
    _p("Kiev", 50.450, 30.523),
]
