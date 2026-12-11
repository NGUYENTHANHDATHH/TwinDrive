# SET_UP_CARLA1: cài CARLA 1.0 (Unreal Engine 5.8) lên Pod mới

Hướng dẫn dựng một Pod chạy CARLA 1.0. Client và server phải cùng phiên bản.

**Trạng thái:** đã chạy theo hướng dẫn này ngày 08/12/2026 trên Pod RTX 3090 (driver 580). Kết quả:
- `smoke_test.py` pass 13/13.
- `rig.py --check`: góc quay khớp (`get_matrix` lệch khoảng 5e-8), xe hiện đúng ở cả 6 camera. Riêng `CAM_BACK_LEFT` FAIL vì xe mốc bị một vật của map Town 10 mới che mất một nửa.
- `replay.py --rig nuscenes` chạy hết scene-0061: nhận ra 223/223 actor; 2D IoU (CARLA) 0.61, mask từ 2000 px trở lên 0.80.

Những chỗ còn dấu ⚠ là chưa kiểm chứng.

Các bước đi từ tạo SSH key trên máy bạn tới chạy code trên Pod bằng VS Code.

---

## Thông số CARLA 1.0

| Mục | Giá trị |
| --- | --- |
| Engine | UE 5.8 (Lumen, tùy chọn ray tracing) |
| VRAM | **Từ 16 GB**: mỗi GPU 24 GB chỉ chạy **một** server |
| Driver NVIDIA | **550 trở lên** (RTX 50: 570 trở lên) |
| Ổ đĩa | **13 GB nén, 15 GB giải nén** (đo ngày 08/12/2026). Con số 225 GB trong tài liệu là cho bản build từ source |
| Script chạy | `CarlaUnreal.sh` |
| Client Python | Wheel đi kèm bản tải (3.10–3.15), **PyPI chưa có 1.0** |
| Map mặc định | `Town10HD_Opt` |
| `-carla-rpc-port` | ⚠ Không thấy trong tài liệu |

## Bước 1. Tạo SSH key trên máy bạn

Mỗi người dùng key riêng. Lệnh giống nhau trên Windows (PowerShell), macOS và Linux:

```bash
ssh-keygen -t ed25519 -C "ten-ban@twindrive"   # bỏ qua nếu đã có ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub
```

Dòng `ssh-ed25519 AAAA...` in ra là public key, được phép chia sẻ. File **không** có đuôi `.pub` là private key: không gửi cho ai, không commit lên git.

## Bước 2. Gắn public key vào Runpod

Đăng nhập <https://console.runpod.io> → **Settings → SSH Public Keys** → dán public key (mỗi key một dòng) → **Update Public Key**.

Key được nạp vào Pod **lúc Pod khởi động**. Pod đang chạy chỉ nhận key mới sau khi restart, hoặc thêm tạm (mất khi restart) bằng lệnh chạy trên Pod:

```bash
echo 'ssh-ed25519 AAAA... ten-dong-doi' >> /root/.ssh/authorized_keys
```

## Bước 3. Tạo Pod

Console → **Pods → Deploy**:

| Mục | Giá trị | Lý do |
| --- | --- | --- |
| Cloud | Community Cloud | Rẻ hơn Secure khoảng một nửa |
| GPU | **1× RTX 3090** (24 GB) hoặc 4090 | Có trong danh sách CARLA 1.0 hỗ trợ, đủ 16 GB VRAM |
| Template | **Runpod PyTorch 2.4.0** (`runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04`) | Ubuntu 22.04 và Python 3.11 đều được 1.0 hỗ trợ |
| CUDA filter | **12.4 trở lên** | CUDA 12.4 cần driver từ 550, đúng yêu cầu tối thiểu của CARLA 1.0 |
| Volume Disk (`/workspace`) | **100 GB** | CARLA 15 GB (lúc giải nén cần thêm 13 GB cho file nén), nuScenes mini 5 GB, venv và output |
| Container Disk | 25–30 GB | Gói apt. Bị xóa mỗi lần Stop/restart |
| Exposed TCP ports | Giữ **22** | SSH và VS Code |

Sau khi Pod chạy, kiểm tra driver **trước khi tải gì**:

```bash
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv
# cần driver_version >= 550; nếu thấp hơn, Terminate rồi tạo Pod trên máy khác
```

## Bước 4. SSH vào Pod

Bấm vào Pod → **Connect**, lấy lệnh **SSH over exposed TCP** và chạy trên máy bạn:

```bash
ssh root@<IP> -p <PORT> -i ~/.ssh/id_ed25519
```

Lần đầu gõ `yes` để chấp nhận host key. Không dùng kiểu proxy `ssh.runpod.io`: nó không chạy được với VS Code.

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

File nén chứa sẵn thư mục `Carla-1.0-Linux-Shipping/`. Vì vậy phải dùng `--strip-components=1`, nếu không `CarlaUnreal.sh` sẽ nằm ở `carla/Carla-1.0-Linux-Shipping/`.

Chỉ cần thêm Town01–07 hoặc Town13 thì tải gói `AdditionalMaps_1.0.tar.gz` ở trang release rồi chạy:

```bash
cd /workspace/carla && python3 Tools/carla_pack.py install /workspace/AdditionalMaps_1.0.tar.gz --server .   # ⚠ chưa thử
```

### 5.3. Tải nuScenes v1.0-mini (4.2 GB, ~2 phút)

nuScenes chỉ cho dùng **phi thương mại**. Mỗi người nên có tài khoản trên <https://www.nuscenes.org> và đồng ý điều khoản trước khi tải.

```bash
mkdir -p /workspace/data/nuscenes && cd /workspace/data
wget -c https://www.nuscenes.org/data/v1.0-mini.tgz
tar xzf v1.0-mini.tgz -C nuscenes && rm v1.0-mini.tgz
ls nuscenes    # phải thấy: maps  samples  sweeps  v1.0-mini
```

### 5.4. Tạo venv và cài client 1.0

```bash
cd /workspace
python -m venv --system-site-packages venv
/workspace/venv/bin/pip install --ignore-installed -r /workspace/TwinDrive/requirements.txt
/workspace/venv/bin/pip install /workspace/carla/PythonAPI/carla/dist/carla-1.0-cp311-cp311-linux_x86_64.whl
cd /tmp && /workspace/venv/bin/python -c "import carla, importlib.metadata as m; print(m.version('carla'))"   # 1.0
```

PyPI chưa có client 1.0, nên phải cài wheel nằm trong bản tải. Thư mục `dist/` có wheel cho Python 3.10–3.15; chọn đúng bản `cp3xx` của Python trong venv.

### 5.5. Script `setup_pod.sh`

Các script của Pod nằm trong [scripts/](scripts/). Copy sang `/workspace` (Volume Disk, còn lại sau khi restart) rồi chạy. Chạy lại `setup_pod.sh` sau mỗi lần restart Pod:

```bash
cp /workspace/TwinDrive/scripts/*.sh /workspace/ && chmod +x /workspace/*.sh
/workspace/setup_pod.sh
```

| Script | Việc |
| --- | --- |
| `setup_pod.sh` | apt (Vulkan, ffmpeg), trỏ Vulkan sang ICD EGL, user `carla`, tự bật venv |
| `restart_carla.sh` | Tắt server cũ, bật CARLA 1.0 bằng user `carla`, **chờ tới khi client kết nối được** (tối đa 10 phút; exit 1 nếu không lên). `export.py --restart` dùng script này |
| `setup_mmdet3d.sh` | venv riêng `/workspace/venv_mmdet3d` cho `detect.py` (Phase 6) và checkpoint PointPillars. Chạy một lần, khoảng 15 phút |

Cách trỏ Vulkan sang EGL đã kiểm chứng với UE5 (Pod RTX 3090, 10/12/2026).

### 5.6. Kiểm tra GPU và unit test

```bash
VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json vulkaninfo --summary 2>/dev/null | grep deviceName
# phải thấy NVIDIA GeForce RTX 3090 (thấy llvmpipe là sai)

cd /workspace/TwinDrive && python -m pytest tests -q
```

Các test này không cần server CARLA.

## Bước 6. Khai báo Pod trong SSH config trên máy bạn

Mở (chưa có thì tạo) `C:\Users\<ban>\.ssh\config` trên Windows, hoặc `~/.ssh/config` trên macOS / Linux, rồi thêm:

```
Host twindrive-pod
    HostName <IP>
    Port <PORT>
    User root
    IdentityFile ~/.ssh/id_ed25519
    ServerAliveInterval 30
```

`<IP>` và `<PORT>` lấy từ lệnh SSH ở Bước 4. Thử bằng `ssh twindrive-pod`.

## Bước 7. Kết nối VS Code

1. Cài extension **Remote - SSH** (`ms-vscode-remote.remote-ssh`).
2. `F1` → **Remote-SSH: Connect to Host...** → `twindrive-pod`. Nếu hỏi hệ điều hành, chọn **Linux**.
3. **File → Open Folder** → `/workspace/TwinDrive`.
4. Tab Extensions → **Python** → **Install in SSH: twindrive-pod**.
5. `F1` → **Python: Select Interpreter** → **Enter interpreter path** → `/workspace/venv/bin/python`.

## Bước 8. Chạy server CARLA 1.0

Cách nhanh: `/workspace/restart_carla.sh` (bật rồi chờ tới khi server trả lời, khoảng 30 giây khi shader đã biên dịch). Làm tay:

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
python dump_blueprints.py --out blueprints_carla1.json   # đo kích thước bộ xe và người của 1.0
python replay.py --dataroot /workspace/data/nuscenes --scene scene-0061 --catalog blueprints_carla1.json \
    --rig nuscenes --out out/replay/carla1 --max-seconds 2
```

---

## Sau khi Start lại Pod

1. Xem lại lệnh SSH ở **Connect**: IP và PORT có thể đã đổi, sửa `HostName` và `Port` trong SSH config.
2. Kết nối VS Code, chạy `/workspace/setup_pod.sh`, mở terminal mới để venv tự bật.
3. Bật CARLA như Bước 8.

## Chi phí: Stop hay Terminate

| Thao tác | Mất gì | Còn tính tiền |
| --- | --- | --- |
| **Stop** | GPU được trả lại; mất apt, user, file ngoài `/workspace` | Phí lưu volume disk |
| **Terminate** | **Mất toàn bộ**, kể cả `/workspace` | Không |

Pod đang Running tính tiền theo giờ kể cả khi không làm gì, nên xong việc thì Stop. Sao lưu kết quả render ra ngoài Pod: sau khi Stop, máy đó có thể hết GPU và không Start lại được.

## Xử lý lỗi

| Triệu chứng | Nguyên nhân | Cách sửa |
| --- | --- | --- |
| `Permission denied (publickey)` | Pod chưa có public key của bạn, hoặc sai file key | Làm lại Bước 2; kiểm tra `-i` trỏ đúng private key |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | Pod mới hoặc IP/port đã đổi | `ssh-keygen -R "[<IP>]:<PORT>"` rồi kết nối lại |
| VS Code báo `Could not establish connection` | Đang dùng địa chỉ proxy, hoặc Pod vừa Start | Dùng SSH trực tiếp (Bước 4); thử `ssh twindrive-pod` trong terminal trước |
| `vulkaninfo` thấy `llvmpipe` | Chưa trỏ Vulkan sang EGL | Chạy `/workspace/setup_pod.sh` |
| CARLA thoát ngay, log có `Refusing to run with root privileges` | Chạy bằng root | Bật qua `/workspace/restart_carla.sh` hoặc `su carla -c '...'` như Bước 8 |
| `ModuleNotFoundError: No module named 'carla'` | Đang dùng Python hệ thống | `source /workspace/venv/bin/activate`; trong VS Code chọn interpreter của venv |
| Client báo sai phiên bản hoặc không kết nối được | venv đang cài client khác phiên bản server | Làm lại mục 5.4, kiểm tra phiên bản là `1.0` |
| Server thoát ngay, log có lỗi VRAM hoặc driver | GPU dưới 16 GB hoặc driver dưới 550 | Kiểm tra bằng `nvidia-smi` ở Bước 3, đổi Pod |
| `No space left on device` khi giải nén | Volume quá nhỏ | Tăng Volume Disk trong console (không mất dữ liệu) |
| Timeout ở lần chạy đầu | UE5 đang biên dịch shader | Chờ thêm, `tail -f /tmp/carla.log` |
