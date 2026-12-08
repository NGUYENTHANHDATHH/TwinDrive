"""Phase 0 smoke test: one car with RGB, depth, semantic camera, LiDAR and radar; save one frame
of each and check it by numbers, so a headless server can be judged without a screen.

Usage (CARLA server running): python smoke_test.py --port 2000 --out out/smoke
Writes rgb.png, depth.png, semantic.png, lidar_bev.png, lidar.npy, radar.npy, report.txt.
Exit code 0 only if every check passes. Sensors roughly follow PLAN.md Phase 3 (nuScenes-like).
"""
import argparse
import os
import queue
import sys
import time

import carla
import cv2
import numpy as np

LIDAR_RANGE = 70.0


def sensor_specs():
    cam = {"image_size_x": "1600", "image_size_y": "900", "fov": "70"}
    return {  # name: (blueprint, attributes, mount on the car)
        "rgb": ("sensor.camera.rgb", cam, carla.Transform(carla.Location(x=1.5, z=1.6))),
        "depth": ("sensor.camera.depth", cam, carla.Transform(carla.Location(x=1.5, z=1.6))),
        "semantic": ("sensor.camera.semantic_segmentation", cam, carla.Transform(carla.Location(x=1.5, z=1.6))),
        # close to nuScenes HDL-32E: 32 channels, 20 Hz, +10/-30 deg vertical
        "lidar": ("sensor.lidar.ray_cast", {"channels": "32", "range": str(LIDAR_RANGE), "rotation_frequency": "20",
                                            "points_per_second": "600000", "upper_fov": "10", "lower_fov": "-30"},
                  carla.Transform(carla.Location(z=1.85))),
        # close to the ARS 408 front radar
        "radar": ("sensor.other.radar", {"horizontal_fov": "90", "vertical_fov": "10", "range": "100",
                                         "points_per_second": "3000"},
                  carla.Transform(carla.Location(x=2.3, z=0.5))),
    }


def lidar_bev(points, meters=LIDAR_RANGE, px_per_m=8):
    """Top view, ego at the center, CARLA x (forward) pointing up."""
    size = int(2 * meters * px_per_m)
    img = np.zeros((size, size, 3), np.uint8)
    u = (size / 2 + points[:, 1] * px_per_m).astype(int)
    v = (size / 2 - points[:, 0] * px_per_m).astype(int)
    ok = (u >= 0) & (u < size) & (v >= 0) & (v < size)
    z = np.clip((points[ok, 2] + 2.5) / 5.0, 0, 1)  # color by height
    img[v[ok], u[ok]] = np.stack([255 * (1 - z), 255 * z, np.full_like(z, 255)], axis=1).astype(np.uint8)
    cv2.circle(img, (size // 2, size // 2), 4, (0, 0, 255), -1)
    return img


def check(results, name, ok, detail):
    results.append((name, bool(ok), detail))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=2000)
    ap.add_argument("--out", default="out/smoke")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    client = carla.Client(a.host, a.port)
    client.set_timeout(20)
    world = client.get_world()
    lib = world.get_blueprint_library()
    results, actors, data = [], [], {}

    # server speed: frames per wall-clock second (async mode, nothing spawned yet)
    f0, t0 = world.get_snapshot().frame, time.time()
    time.sleep(3)
    fps = (world.get_snapshot().frame - f0) / (time.time() - t0)
    check(results, "server ticks/s >= 10", fps >= 10, f"{fps:.1f}")

    try:
        car = None
        for sp in world.get_map().get_spawn_points():
            car = world.try_spawn_actor(lib.find("vehicle.tesla.model3"), sp)
            if car:
                break
        check(results, "spawn car", car is not None, "vehicle.tesla.model3")
        if car is None:
            raise RuntimeError("no free spawn point")
        actors.append(car)

        queues = {}
        for name, (bp_id, attrs, mount) in sensor_specs().items():
            bp = lib.find(bp_id)
            for k, v in attrs.items():
                bp.set_attribute(k, v)
            s = world.spawn_actor(bp, mount, attach_to=car)
            actors.append(s)
            queues[name] = queue.Queue()
            s.listen(queues[name].put)

        time.sleep(2)  # let the car settle on the road and every sensor produce full sweeps
        for name, q in queues.items():
            while True:  # keep only the newest measurement
                try:
                    data[name] = q.get(timeout=10 if name not in data else 0.01)
                except queue.Empty:
                    break
            check(results, f"{name} produced data", name in data, "")
    finally:
        for s in actors[1:]:
            s.stop()
        for actor in reversed(actors):
            actor.destroy()

    def image(m):
        return np.frombuffer(m.raw_data, np.uint8).reshape(m.height, m.width, 4)[:, :, :3]

    if "rgb" in data:
        rgb = image(data["rgb"])
        cv2.imwrite(os.path.join(a.out, "rgb.png"), rgb)
        check(results, "rgb not blank (pixel std > 10)", rgb.std() > 10, f"std {rgb.std():.1f}")
    if "depth" in data:
        bgr = image(data["depth"]).astype(np.float64)
        meters = 1000 * (bgr[:, :, 2] + bgr[:, :, 1] * 256 + bgr[:, :, 0] * 65536) / (256 ** 3 - 1)
        data["depth"].convert(carla.ColorConverter.LogarithmicDepth)
        cv2.imwrite(os.path.join(a.out, "depth.png"), image(data["depth"]))
        near = np.percentile(meters, 5)
        check(results, "depth: 5th percentile within 0.5-100 m", 0.5 < near < 100, f"p5 {near:.1f} m, median {np.median(meters):.1f} m")
    if "semantic" in data:
        n_classes = len(np.unique(image(data["semantic"])[:, :, 2]))  # tag is in the red channel
        data["semantic"].convert(carla.ColorConverter.CityScapesPalette)
        cv2.imwrite(os.path.join(a.out, "semantic.png"), image(data["semantic"]))
        check(results, "semantic: >= 5 classes in view", n_classes >= 5, f"{n_classes} classes")
    if "lidar" in data:
        pts = np.frombuffer(data["lidar"].raw_data, np.float32).reshape(-1, 4)
        np.save(os.path.join(a.out, "lidar.npy"), pts)
        cv2.imwrite(os.path.join(a.out, "lidar_bev.png"), lidar_bev(pts))
        rng = np.linalg.norm(pts[:, :3], axis=1)
        check(results, "lidar: >= 10000 points per frame", len(pts) >= 10000, f"{len(pts)} points")
        check(results, f"lidar: max range <= {LIDAR_RANGE:g} m", rng.max() <= LIDAR_RANGE + 0.5, f"max {rng.max():.1f} m")
    if "radar" in data:
        r = np.array([[d.depth, d.azimuth, d.altitude, d.velocity] for d in data["radar"]], np.float32).reshape(-1, 4)
        np.save(os.path.join(a.out, "radar.npy"), r)
        check(results, "radar: >= 10 detections", len(r) >= 10,
              f"{len(r)} detections, depth {r[:, 0].min():.1f}-{r[:, 0].max():.1f} m" if len(r) else "0")

    lines = [f"{'PASS' if ok else 'FAIL'}  {name}  {detail}" for name, ok, detail in results]
    report = "\n".join(lines) + f"\n\n{sum(ok for _, ok, _ in results)}/{len(results)} checks passed\n"
    with open(os.path.join(a.out, "report.txt"), "w") as f:
        f.write(report)
    print(report + f"files in {a.out}")
    sys.exit(0 if all(ok for _, ok, _ in results) else 1)


if __name__ == "__main__":
    main()
