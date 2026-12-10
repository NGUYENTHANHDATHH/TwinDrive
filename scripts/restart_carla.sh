#!/bin/sh
# (Re)start the CARLA 1.0 server and block until a client gets an answer (export.py --restart).
pkill -f CarlaUnreal; i=0
while pgrep -f CarlaUnreal >/dev/null && [ $i -lt 30 ]; do sleep 1; i=$((i+1)); done
pkill -9 -f CarlaUnreal; sleep 2
su carla -c "cd /workspace/carla && VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json nohup ./CarlaUnreal.sh -RenderOffScreen -nosound -quality-level=Epic > /tmp/carla.log 2>&1 &"
cd /tmp && for i in $(seq 60); do
  sleep 10
  /workspace/venv/bin/python -c "import carla; c=carla.Client(\"localhost\",2000); c.set_timeout(20); print(c.get_server_version(), c.get_world().get_map().name)" 2>/dev/null && exit 0
done
echo "CARLA did not answer in 10 min" >&2; tail -20 /tmp/carla.log >&2; exit 1
