#!/bin/sh
# Phase 6 detector venv (detect.py), separate from /workspace/venv: the CARLA batch must keep its own packages.
# This set has prebuilt mmcv wheels (no CUDA compile); checked 2026-12-10 on an RTX 3090 pod, driver 580.
set -e
cd /workspace
python -m venv venv_mmdet3d
venv_mmdet3d/bin/pip install -q -U pip
venv_mmdet3d/bin/pip install -q torch==2.1.2 torchvision==0.16.2 --index-url https://download.pytorch.org/whl/cu121
venv_mmdet3d/bin/pip install -q "numpy<2" openmim mmengine==0.10.7
venv_mmdet3d/bin/pip install -q mmcv==2.1.0 -f https://download.openmmlab.com/mmcv/dist/cu121/torch2.1/index.html
venv_mmdet3d/bin/pip install -q mmdet==3.2.0 mmdet3d==1.4.0
mkdir -p checkpoints
venv_mmdet3d/bin/mim download mmdet3d --config pointpillars_hv_fpn_sbn-all_8xb4-2x_nus-3d --dest checkpoints
echo "mmdet3d ok"
