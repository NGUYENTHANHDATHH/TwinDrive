"""Build blueprints_carla1.json (input of convert.py) from a running CARLA server.

Bounding boxes only exist on spawned actors, so each blueprint is spawned once high above
the map, measured, and destroyed. Needs CARLA; not covered by the unit tests.
Usage: python dump_blueprints.py --out blueprints_carla1.json
"""
import argparse
import json

import carla

PROPS = {"cone": "static.prop.trafficcone*", "barrier": "static.prop.streetbarrier*"}
MIN_EXTENT = 0.01  # m; some actors (often static props) report an all-zero bounding box


def valid_extent(extent):
    return min(extent) >= MIN_EXTENT


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=2000)
    ap.add_argument("--out", default="blueprints_carla1.json")
    a = ap.parse_args()

    client = carla.Client(a.host, a.port)
    client.set_timeout(20)
    world = client.get_world()
    lib = world.get_blueprint_library()
    spot = world.get_map().get_spawn_points()[0]
    spot.location.z += 50

    groups = [(bp, bp.get_attribute("base_type").as_str().lower() if bp.has_attribute("base_type") else None)
              for bp in lib.filter("vehicle.*")]
    groups += [(bp, "pedestrian") for bp in lib.filter("walker.pedestrian.*")]
    groups += [(bp, g) for g, pattern in PROPS.items() for bp in lib.filter(pattern)]

    catalog = {}
    for bp, group in groups:
        if not group:
            print("skip (no base_type):", bp.id)
            continue
        actor = world.try_spawn_actor(bp, spot)
        if actor is None:
            print("skip (spawn failed):", bp.id)
            continue
        try:
            bb = actor.bounding_box
            extent = [bb.extent.x, bb.extent.y, bb.extent.z]
        finally:
            actor.destroy()  # never leave a test actor in the shared world
        if not valid_extent(extent):
            print("skip (empty bounding box):", bp.id, extent)
            continue
        catalog.setdefault(group, []).append({
            "id": bp.id,
            "extent": extent,
            "location": [bb.location.x, bb.location.y, bb.location.z],
        })

    with open(a.out, "w") as f:
        json.dump(catalog, f, indent=1)
    print({g: len(v) for g, v in catalog.items()}, "->", a.out)


if __name__ == "__main__":
    main()
