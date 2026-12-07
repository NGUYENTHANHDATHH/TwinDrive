"""Live CARLA spectator view in the browser, for headless servers (Runpod pod).

Run on the pod:   python carla_view.py --port 2000
On your machine:  ssh -L 8000:localhost:8000 twindrive-pod   (VS Code Remote-SSH forwards it for you)
Open:             http://localhost:8000
Keys: W/S forward/back, A/D left/right, Q/E down/up, arrows turn, +/- move step.
"""
import argparse
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import carla
import cv2
import numpy as np

PAGE = b"""<!doctype html><html><head><meta charset="utf-8"><title>CARLA view</title>
<style>body{margin:0;background:#111;color:#ccc;font:14px sans-serif;text-align:center}
img{max-width:100vw;max-height:92vh}</style></head><body>
<img src="/stream" alt="CARLA spectator camera">
<p>W/S A/D Q/E: move &middot; arrows: turn &middot; +/-: step &middot; <span id="s"></span></p>
<script>
document.addEventListener('keydown', e => {
  fetch('/key?k=' + encodeURIComponent(e.key)).then(r => r.text()).then(t => s.textContent = t);
  if (e.key.startsWith('Arrow')) e.preventDefault();
});
</script></body></html>"""


class View:
    def __init__(self, world, w, h, fov):
        self.spectator = world.get_spectator()
        bp = world.get_blueprint_library().find("sensor.camera.rgb")
        bp.set_attribute("image_size_x", str(w))
        bp.set_attribute("image_size_y", str(h))
        bp.set_attribute("fov", str(fov))
        self.camera = world.spawn_actor(bp, carla.Transform(), attach_to=self.spectator)
        self.jpeg, self.cond, self.step, self.quality = b"", threading.Condition(), 2.0, 60
        self.camera.listen(self._on_image)

    def _on_image(self, img):
        bgr = np.frombuffer(img.raw_data, np.uint8).reshape(img.height, img.width, 4)[:, :, :3]
        ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, self.quality])
        if ok:
            with self.cond:
                self.jpeg = buf.tobytes()
                self.cond.notify_all()

    def key(self, k):
        t = self.spectator.get_transform()
        f, r = t.get_forward_vector(), t.get_right_vector()
        moves = {"w": f, "s": f * -1, "d": r, "a": r * -1,
                 "e": carla.Vector3D(z=1), "q": carla.Vector3D(z=-1)}
        if k.lower() in moves:
            t.location += moves[k.lower()] * self.step
        elif k == "ArrowLeft":
            t.rotation.yaw -= 5
        elif k == "ArrowRight":
            t.rotation.yaw += 5
        elif k == "ArrowUp":
            t.rotation.pitch = min(t.rotation.pitch + 5, 89)
        elif k == "ArrowDown":
            t.rotation.pitch = max(t.rotation.pitch - 5, -89)
        elif k in "+=":
            self.step *= 2
        elif k == "-":
            self.step /= 2
        self.spectator.set_transform(t)
        l, rot = t.location, t.rotation
        return f"x={l.x:.1f} y={l.y:.1f} z={l.z:.1f} yaw={rot.yaw:.0f} pitch={rot.pitch:.0f} step={self.step:g}m"


def make_handler(view):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/key?k="):
                body = view.key(unquote(self.path[7:])).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/stream":
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f")
                self.end_headers()
                try:
                    while True:
                        with view.cond:
                            view.cond.wait(timeout=2)
                            jpg = view.jpeg
                        self.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpg))
                        self.wfile.write(jpg + b"\r\n")
                        time.sleep(view.frame_dt)  # cap bandwidth: uncapped CARLA pushes ~50 fps through the SSH tunnel
                except (BrokenPipeError, ConnectionResetError):
                    pass  # browser tab closed
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(PAGE)

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=2000, help="CARLA RPC port")
    ap.add_argument("--http", type=int, default=8000, help="browser port")
    ap.add_argument("--width", type=int, default=800)
    ap.add_argument("--height", type=int, default=450)
    ap.add_argument("--fov", type=float, default=90)
    ap.add_argument("--fps", type=float, default=8, help="max frames/s sent to the browser")
    ap.add_argument("--quality", type=int, default=45, help="JPEG quality 1-100")
    a = ap.parse_args()

    client = carla.Client(a.host, a.port)
    client.set_timeout(20)
    view = View(client.get_world(), a.width, a.height, a.fov)
    view.frame_dt, view.quality = 1 / a.fps, a.quality
    # Localhost only: reach it through an SSH tunnel, never expose the pod's spectator publicly.
    server = ThreadingHTTPServer(("127.0.0.1", a.http), make_handler(view))
    # Background jobs ignore SIGINT and SIGTERM skips `finally`; without this the camera stays in the world.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    print(f"CARLA view on http://localhost:{a.http}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        view.camera.stop()
        view.camera.destroy()


if __name__ == "__main__":
    main()
