# SET_UP_CARLA1: cài CARLA 1.0 (Unreal Engine 5.8) lên Pod mới

Hướng dẫn dựng **một Pod riêng** để thử CARLA 1.0. Pod đang chạy 0.9.16 ([SET_UP.md](SET_UP.md)) giữ nguyên: client và server phải cùng phiên bản, nên không cài lẫn hai bản trên một Pod.

**Trạng thái:** đã chạy theo hướng dẫn này ngày 08/12/2026 trên Pod RTX 3090 (driver 580). Kết quả:
- `smoke_test.py` pass 13/13.
- `rig.py --check`: góc quay khớp (`get_matrix` lệch khoảng 5e-8), xe hiện đúng ở cả 6 camera. Riêng `CAM_BACK_LEFT` FAIL vì xe mốc bị một vật của map Town 10 mới che mất một nửa.
- `replay.py --rig nuscenes` chạy hết scene-0061: nhận ra 223/223 actor; 2D IoU (CARLA) 0.61, mask từ 2000 px trở lên 0.80.

Những chỗ còn dấu ⚠ là chưa kiểm chứng.

SSH key, cách kết nối, SSH config và VS Code giống hệt SET_UP.md. Dưới đây chỉ ghi những chỗ khác.

---

## Khác gì so với 0.9.16

| | 0.9.16 | 1.0 |
| --- | --- | --- |
| Engine | UE 4.26 | UE 5.8 (Lumen, tùy chọn ray tracing) |
| VRAM | ~5 GB ở mức Low | **Từ 16 GB**: mỗi GPU 24 GB chỉ chạy **một** server |
| Driver NVIDIA | | **550 trở lên** (RTX 50: 570 trở lên) |
| Ổ đĩa | 19 GB | **13 GB nén, 15 GB giải nén** (đo ngày 08/12/2026). Con số 225 GB trong tài liệu là cho bản build từ source |
| Script chạy | `CarlaUE4.sh` | `CarlaUnreal.sh` |
| Client Python | `carla==0.9.16` từ PyPI | Wheel đi kèm bản tải (3.10–3.15), **PyPI chưa có 1.0**. Client 0.9.x không kết nối được server 1.0 |
| Map mặc định | `Town10HD_Opt` | `Town10HD_Opt` (vẫn giữ) |
| `-carla-rpc-port` | Có | ⚠ Không thấy trong tài liệu |

## Bước 1–2. SSH key, Runpod

Làm như Bước 1–2 trong [SET_UP.md](SET_UP.md). Đã làm rồi thì bỏ qua.

## Bước 3. Tạo Pod

Console → **Pods → Deploy**:

| Mục | Giá trị | Lý do |
| --- | --- | --- |
| Cloud | Community Cloud | Như SET_UP.md |
| GPU | **1× RTX 3090** (24 GB) hoặc 4090 | Có trong danh sách CARLA 1.0 hỗ trợ, đủ 16 GB VRAM |
| Template | **Runpod PyTorch 2.4.0** (`runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04`) | Ubuntu 22.04 và Python 3.11 đều được 1.0 hỗ trợ |
| CUDA filter | **12.4 trở lên** | CUDA 12.4 cần driver từ 550, đúng yêu cầu tối thiểu của CARLA 1.0 |
| Volume Disk (`/workspace`) | **100 GB** | CARLA 15 GB (lúc giải nén cần thêm 13 GB cho file nén), nuScenes mini 5 GB, venv và output |
| Container Disk | 25–30 GB | Như SET_UP.md |
| Exposed TCP ports | Giữ **22** | SSH và VS Code |

Sau khi Pod chạy, kiểm tra driver **trước khi tải gì**:

```bash
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv
# cần driver_version >= 550; nếu thấp hơn, Terminate rồi tạo Pod trên máy khác
```

## Bước 4. SSH vào Pod

Như Bước 4 trong SET_UP.md.

## Bước 5. Cài đặt trên Pod

### 5.1. Clone repo

```bash
cd /workspace
git clone https://github.com/NGUYENTHANHDATHH/TwinDrive.git
```

### 5.2. Tải CARLA 1.0

```bash
cd /workspace
mkdir -p carla
wget -c https://downloads.carlasim.com/Linux/CARLA_1.0.tar.gz      # 13 GB, ~7 phút
tar xzf CARLA_1.0.tar.gz -C carla --strip-components=1 && rm CARLA_1.0.tar.gz
ls carla            # phải thấy CarlaUnreal.sh, PythonAPI
```

File nén chứa sẵn thư mục `Carla-1.0-Linux-Shipping/`, khác với 0.9.16. Vì vậy phải dùng `--strip-components=1`, nếu không `CarlaUnreal.sh` sẽ nằm ở `carla/Carla-1.0-Linux-Shipping/`.

Chỉ cần thêm Town01–07 hoặc Town13 thì tải gói `AdditionalMaps_1.0.tar.gz` ở trang release rồi chạy:

```bash
cd /workspace/carla && python3 Tools/carla_pack.py install /workspace/AdditionalMaps_1.0.tar.gz --server .   # ⚠ chưa thử
```

### 5.3. Tải nuScenes v1.0-mini

Như mục 5.3 trong SET_UP.md.

### 5.4. Tạo venv và cài client 1.0

```bash
cd /workspace
python -m venv --system-site-packages venv
/workspace/venv/bin/pip install --ignore-installed -r /workspace/TwinDrive/requirements.txt
/workspace/venv/bin/pip uninstall -y carla      # gỡ carla==0.9.16 mà requirements.txt vừa cài
/workspace/venv/bin/pip install /workspace/carla/PythonAPI/carla/dist/carla-1.0-cp311-cp311-linux_x86_64.whl
cd /tmp && /workspace/venv/bin/python -c "import carla, importlib.metadata as m; print(m.version('carla'))"   # 1.0
```

- PyPI chỉ có `carla` 0.9.5 và 0.9.16, nên phải cài wheel nằm trong bản tải. Thư mục `dist/` có wheel cho Python 3.10–3.15; chọn đúng bản `cp3xx` của Python trong venv.
- **Phải gỡ 0.9.16 trước.** Nếu chỉ cài đè bằng `--ignore-installed`, hai thư mục `dist-info` cùng tồn tại và Python vẫn nhận là 0.9.16.
- `requirements.txt` vẫn ghi `carla==0.9.16` cho các Pod cũ. Chỉ sửa file này khi cả team đã chuyển sang 1.0.

### 5.5. Script `setup_pod.sh`

Script giống của SET_UP.md, chỉ khác một dòng chú thích. Chạy lại sau mỗi lần restart Pod:

```bash
cat > /workspace/setup_pod.sh <<'EOF'
#!/bin/sh
# Re-run after every pod restart: container disk (/etc, apt, users) resets.
set -e
apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libvulkan1 vulkan-tools xdg-user-dirs ffmpeg
# Headless pod: NVIDIA's GLX Vulkan ICD fails without X; the EGL one works.
sed 's/libGLX_nvidia.so.0/libEGL_nvidia.so.0/' /etc/vulkan/icd.d/nvidia_icd.json > /workspace/nvidia_egl_icd.json
echo 'export VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json' > /etc/profile.d/vulkan.sh
grep -q venv/bin/activate /root/.bashrc || echo '. /workspace/venv/bin/activate' >> /root/.bashrc
id carla >/dev/null 2>&1 || useradd -m carla   # Unreal refuses to run as root
chown -R carla /workspace/carla
echo 'setup ok'
EOF
chmod +x /workspace/setup_pod.sh
/workspace/setup_pod.sh
```

Cách trỏ Vulkan sang EGL đã kiểm chứng với UE4. ⚠ Với UE5 chưa thử: nếu log báo lỗi Vulkan, thử bật mà không có `VK_ICD_FILENAMES`.

### 5.6. Kiểm tra GPU và unit test

```bash
VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json vulkaninfo --summary 2>/dev/null | grep deviceName
# phải thấy NVIDIA GeForce RTX 3090 (thấy llvmpipe là sai)

cd /workspace/TwinDrive && python -m pytest tests -q
```

Các test này không cần server CARLA, nên phải pass như trên 0.9.16.

## Bước 6–7. SSH config, VS Code

Như SET_UP.md. Đặt tên host khác để không lẫn với Pod cũ, ví dụ `Host twindrive-carla1`.

## Bước 8. Chạy server CARLA 1.0

```bash
su carla -c 'cd /workspace/carla && VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json nohup ./CarlaUnreal.sh -RenderOffScreen -nosound -quality-level=Epic > /tmp/carla.log 2>&1 &'

# UE5 khởi động lâu hơn UE4 (lần đầu còn biên dịch shader): chờ rồi thử lại tới khi được
sleep 60
python -c "import carla; c=carla.Client('localhost',2000); c.set_timeout(60); print(c.get_server_version(), c.get_world().get_map().name)"
# 1.0 Carla/Maps/Town10HD_Opt

nvidia-smi    # ghi lại số VRAM thật vào bảng ở đầu file
```

- `-quality-level`: `Low`, `Medium`, `High` hoặc `Epic` (phân biệt hoa thường, mặc định là `Epic`). Mỗi Pod chỉ có một server nên dùng `Epic`.
- Cổng mặc định là 2000–2002, mỗi Pod chỉ chạy **một** server.
- **VRAM:** replay với `--rig nuscenes` ở mức `Epic` dùng tới 22–24 GB trên card 24 GB. Khi chạy nhiều scene liền nhau, hãy bật lại server trước mỗi scene; một server chạy 8 lần replay liên tiếp đã sập vì Vulkan `Out Of Memory`. Nếu không cần ảnh depth thì thêm `--no-depth`.
- Tắt server: `pkill -f CarlaUnreal` (Pod này chỉ có server của bạn).

## Bước 9. Kiểm tra code TwinDrive có chạy đúng với 1.0 không

Làm **theo thứ tự**. Nếu một bước FAIL thì dừng, đừng chạy replay.

```bash
cd /workspace/TwinDrive

# 1. Sensor cơ bản: camera, depth, semantic, LiDAR, radar
python smoke_test.py --out out/smoke_carla1

# 2. Hướng camera và id trong ảnh instance
mkdir -p out/rig_carla1
python rig.py --dataroot /workspace/data/nuscenes --scene scene-0061 --check --dump out/rig_carla1
```

Cách đọc kết quả `rig.py --check`:

| Dòng in ra | Nếu FAIL nghĩa là | Phải sửa ở |
| --- | --- | --- |
| `get_matrix vs S R_cam B: max diff ...` lớn hơn `1e-5` | CARLA 1.0 đã đổi thứ tự xoay pitch/roll. Mọi pose có pitch hoặc roll đều sai | `carla_rotation_matrix` và `carla_euler` trong [convert.py](convert.py) |
| `car not visible: FAIL` ở **mọi** camera | Không ghép được id trong ảnh instance với actor. Trên 1.0, id trong ảnh là `AActor::GetUniqueID()`, không phải `actor.id`; `rig.instance_ids` đã xử lý chuyện này | Xem log của `instance_ids` |
| `box-center gap` lớn ở **một** camera | Xe mốc bị vật trong map che (đã gặp ở `CAM_BACK_LEFT` trên Town 10 của 1.0) | Không cần sửa code; xem ảnh trong `--dump` |
| Lỗi `blueprint not found: vehicle.tesla.model3` | 1.0 đổi bộ xe | Đổi tên mẫu xe trong `check` |

Nếu cả hai bước đều PASS:

```bash
python dump_blueprints.py --out blueprints_carla1.json   # bộ xe và người của 1.0 khác 0.9.16; không ghi đè blueprints.json
python replay.py --dataroot /workspace/data/nuscenes --scene scene-0061 --catalog blueprints_carla1.json \
    --rig nuscenes --out out/replay/carla1 --max-seconds 2
```

Đo lại từng dòng trong bảng "Hành vi của CARLA 0.9.16 đã đo" ở [PHASE_3.md](PHASE_3.md). **Không so trực tiếp** số đo trên 1.0 với số trên 0.9.16.

---

## Xử lý lỗi riêng của 1.0

Lỗi chung về SSH và VS Code: xem SET_UP.md.

| Triệu chứng | Nguyên nhân | Cách sửa |
| --- | --- | --- |
| `./CarlaUE4.sh: No such file` | Dùng lệnh của 0.9.16 | Bản 1.0 dùng `./CarlaUnreal.sh` |
| Client báo sai phiên bản hoặc không kết nối được | venv còn client `carla==0.9.16` | Làm lại mục 5.4, kiểm tra phiên bản là `1.0` |
| Server thoát ngay, log có lỗi VRAM hoặc driver | GPU dưới 16 GB hoặc driver dưới 550 | Kiểm tra bằng `nvidia-smi` ở Bước 3, đổi Pod |
| `No space left on device` khi giải nén | Volume quá nhỏ | Tăng Volume Disk trong console (không mất dữ liệu) |
| Timeout ở lần chạy đầu | UE5 đang biên dịch shader | Chờ thêm, `tail -f /tmp/carla.log` |
