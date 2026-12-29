"""Regenerate the CC0 Sample Town extracts with the optional Overture extra."""

import json
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon, box

SAMPLE = Path(__file__).parents[1] / "src/geoproduct/providers/sample_town"


def generate() -> None:
    import duckdb

    SAMPLE.mkdir(exist_ok=True)
    hospital = "Sample General Hospital"
    layers = {
        "places": [
            ("site", hospital, Point(0.004, 0.004)),
            ("clinic", "Sample Clinic", Point(0.008, 0.008)),
            ("east", "Eastern Site", Point(179.9, 0.004)),
            ("west", "Western Site", Point(-179.9, 0.004)),
        ],
        "buildings": [("block", hospital, box(0.0039, 0.0039, 0.0041, 0.0041))],
        "transportation": [
            ("road", "Sample Street", LineString([(0.001, 0.004), (0.009, 0.004)])),
            ("other", "Bypass", LineString([(0.001, 0.001), (0.001, 0.009), (0.009, 0.009)])),
        ],
        "divisions": [
            ("centre", "Centre", box(0.002, 0.002, 0.006, 0.006)),
            (
                "ring",
                "Outer",
                Polygon(box(0, 0, 0.01, 0.01).exterior, [box(0.002, 0.002, 0.006, 0.006).exterior]),
            ),
        ],
    }
    for theme, rows in layers.items():
        with duckdb.connect() as db:
            db.execute("""CREATE TABLE features(
                id VARCHAR, geometry BLOB,
                bbox STRUCT(xmin DOUBLE,ymin DOUBLE,xmax DOUBLE,ymax DOUBLE),
                names STRUCT("primary" VARCHAR), categories STRUCT("primary" VARCHAR),
                sources STRUCT(dataset VARCHAR, record_id VARCHAR)[], confidence DOUBLE,
                addresses STRUCT(freeform VARCHAR,locality VARCHAR)[],
                height DOUBLE,num_floors INTEGER)""")
            for key, name, geom in rows:
                db.execute(
                    "INSERT INTO features VALUES (?,?,?,?,?,?,?,?,?,?)",
                    [
                        key,
                        geom.wkb,
                        dict(zip(["xmin", "ymin", "xmax", "ymax"], geom.bounds, strict=True)),
                        {"primary": name},
                        {"primary": "hospital" if key == "site" else "clinic"}
                        if theme == "places"
                        else None,
                        [{"dataset": "synthetic", "record_id": key}],
                        0.91 if theme == "places" else None,
                        [{"freeform": "1 Sample Street", "locality": "Sample Town"}]
                        if key == "site"
                        else None,
                        12 if theme == "buildings" else None,
                        3 if theme == "buildings" else None,
                    ],
                )
            geo = json.dumps(
                {
                    "version": "1.1.0",
                    "primary_column": "geometry",
                    "columns": {
                        "geometry": {"encoding": "WKB", "geometry_types": [rows[0][2].geom_type]}
                    },
                }
            )
            db.execute(
                "COPY features TO ? (FORMAT parquet,KV_METADATA {geo: ?})",
                [str(SAMPLE / (theme + ".parquet")), geo],
            )


if __name__ == "__main__":
    generate()
