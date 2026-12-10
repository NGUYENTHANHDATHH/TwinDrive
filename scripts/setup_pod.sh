#!/bin/sh
# Re-run after every pod restart: container disk (/etc, apt, users) resets.
set -e
apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libvulkan1 vulkan-tools xdg-user-dirs ffmpeg
# Headless pod: NVIDIA GLX Vulkan ICD fails without X; the EGL one works.
sed "s/libGLX_nvidia.so.0/libEGL_nvidia.so.0/" /etc/vulkan/icd.d/nvidia_icd.json > /workspace/nvidia_egl_icd.json
echo "export VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json" > /etc/profile.d/vulkan.sh
grep -q venv/bin/activate /root/.bashrc || echo ". /workspace/venv/bin/activate" >> /root/.bashrc
id carla >/dev/null 2>&1 || useradd -m carla   # Unreal refuses to run as root
chown -R carla /workspace/carla
echo "setup ok"
