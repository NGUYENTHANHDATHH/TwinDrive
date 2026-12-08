# SET_UP: chạy TwinDrive trên Runpod qua VS Code Remote-SSH

Hướng dẫn từng bước: tạo SSH key trên máy bạn → thuê GPU Pod trên Runpod → cài CARLA, nuScenes, môi trường Python → mở code trong VS Code chạy thẳng trên Pod.

Đã kiểm chứng ngày 07/12/2026 trên Pod RTX 3090 (Community Cloud, template PyTorch 2.4.0 · CUDA 12.4 · Python 3.11): CARLA 0.9.16 render bằng GPU, nuScenes mini load đủ 10 scene, 10/10 unit test pass.

Thời gian làm lần đầu: khoảng 30 phút. Các lần sau (Pod đã có sẵn): khoảng 2 phút.

---

## Bước 1. Tạo SSH key trên máy bạn

Mỗi người dùng key riêng. Không dùng chung private key.

**Windows (PowerShell), macOS, Linux đều giống nhau:**

```bash
ssh-keygen -t ed25519 -C "ten-ban@twindrive"
```

Nhấn Enter để lưu vào chỗ mặc định (`~/.ssh/id_ed25519`, trên Windows là `C:\Users\<ban>\.ssh\id_ed25519`). Đặt passphrase nếu muốn.

Nếu đã có file `id_ed25519` thì không cần tạo lại, dùng luôn.

In public key ra để copy:

```bash
cat ~/.ssh/id_ed25519.pub
```

Kết quả là **một dòng** dạng `ssh-ed25519 AAAA... ten-ban@twindrive`. Đây là phần được phép chia sẻ. File **không** có đuôi `.pub` là private key: không gửi cho ai, không commit lên git.

## Bước 2. Gắn public key vào Runpod

1. Đăng nhập <https://console.runpod.io>.
2. Vào **Settings → SSH Public Keys**.
3. Dán dòng public key ở Bước 1 vào ô. Có nhiều key thì mỗi key một dòng.
4. Bấm **Update Public Key**.

Key được nạp vào Pod **lúc Pod khởi động**. Pod đang chạy sẽ không nhận key mới cho tới khi restart (xem cách thêm tạm ở phần [Xử lý lỗi](#xử-lý-lỗi)).

## Bước 3. Tạo Pod

Console → **Pods → Deploy**, chọn:

| Mục | Giá trị | Lý do |
| --- | --- | --- |
| Cloud | **Community Cloud** | Rẻ hơn Secure khoảng một nửa (3090: ~$0.22/giờ so với ~$0.50/giờ) |
| GPU | **1× RTX 3090** (24 GB VRAM), hoặc card 24 GB khác nếu hết | CARLA mức Low dùng ~5 GB VRAM, còn dư cho model |
| Template | **Runpod PyTorch 2.4.0** (`runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04`) | Python 3.11 đúng yêu cầu của CARLA 0.9.16 (3.10–3.12); có sẵn SSH server |
| CUDA filter | **12.4** | Khớp với image |
| Volume Disk (`/workspace`) | **100 GB** | CARLA 19 GB + nuScenes mini 5 GB + venv + output render. **Chỉ phần này còn lại khi Stop Pod** |
| Container Disk | **25–30 GB** | Gói apt. Bị xóa mỗi lần Stop/restart |
| Exposed TCP ports | Giữ **22** | Bắt buộc cho SSH trực tiếp và VS Code |

Bấm **Deploy On-Demand**. Chờ Pod chuyển sang **Running** (khoảng 1–2 phút).

## Bước 4. Lấy lệnh SSH và thử kết nối

Bấm vào Pod → **Connect**. Có hai kiểu lệnh SSH:

| Kiểu | Dạng | Dùng cho VS Code? |
| --- | --- | --- |
| **SSH over exposed TCP** (trực tiếp) | `ssh root@<IP> -p <PORT> -i ~/.ssh/id_ed25519` | **Có. Dùng kiểu này** |
| Basic SSH (qua proxy) | `ssh <pod-id>-<xxxx>@ssh.runpod.io -i ~/.ssh/id_ed25519` | Không: chỉ cho terminal, không hỗ trợ SCP/SFTP và VS Code |

Chạy thử lệnh trực tiếp trong terminal máy bạn:

```bash
ssh root@<IP> -p <PORT> -i ~/.ssh/id_ed25519
```

Lần đầu gõ `yes` để chấp nhận host key. Thấy prompt `root@...:~#` là được. Gõ `exit` để thoát.

## Bước 5. Cài đặt trên Pod (chỉ làm một lần cho mỗi Pod mới)

SSH vào Pod rồi chạy lần lượt. Mọi thứ nằm trong `/workspace` nên còn nguyên sau khi Stop/restart.

### 5.1. Clone repo

```bash
cd /workspace
git clone https://github.com/NGUYENTHANHDATHH/TwinDrive.git
```

### 5.2. Tải CARLA 0.9.16 (8.3 GB nén, 19 GB giải nén, ~5 phút)

```bash
cd /workspace
mkdir -p carla
wget -c https://downloads.carlasim.com/Linux/CARLA_0.9.16.tar.gz
tar xzf CARLA_0.9.16.tar.gz -C carla && rm CARLA_0.9.16.tar.gz
```

### 5.3. Tải nuScenes v1.0-mini (4.2 GB, ~2 phút)

nuScenes chỉ cho dùng **phi thương mại**. Mỗi người nên có tài khoản trên <https://www.nuscenes.org> và đồng ý điều khoản trước khi tải.

```bash
mkdir -p /workspace/data/nuscenes && cd /workspace/data
wget -c https://www.nuscenes.org/data/v1.0-mini.tgz
tar xzf v1.0-mini.tgz -C nuscenes && rm v1.0-mini.tgz
ls nuscenes    # phải thấy: maps  samples  sweeps  v1.0-mini
```

### 5.4. Tạo môi trường Python (venv) trong `/workspace`

```bash
cd /workspace
python -m venv --system-site-packages venv
/workspace/venv/bin/pip install --ignore-installed -r /workspace/TwinDrive/requirements.txt
```

- `--system-site-packages`: dùng lại torch có sẵn trong image, khỏi tải lại ~2 GB.
- `--ignore-installed`: ép mọi gói trong `requirements.txt` cài vào venv. Nếu thiếu cờ này, pip có thể bỏ qua gói đang có ở Python hệ thống, mà Python hệ thống bị reset mỗi lần restart.

### 5.5. Tạo script `setup_pod.sh`

Script này cài lại những thứ nằm ngoài `/workspace` (bị xóa mỗi lần restart). Tạo file:

```bash
cat > /workspace/setup_pod.sh <<'EOF'
#!/bin/sh
# Re-run after every pod restart: container disk (/etc, apt, users) resets.
# Python packages persist in /workspace/venv (pip install -r /workspace/TwinDrive/requirements.txt).
set -e
apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libvulkan1 vulkan-tools xdg-user-dirs ffmpeg
# Headless pod: NVIDIA's GLX Vulkan ICD fails without X; the EGL one works.
sed 's/libGLX_nvidia.so.0/libEGL_nvidia.so.0/' /etc/vulkan/icd.d/nvidia_icd.json > /workspace/nvidia_egl_icd.json
echo 'export VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json' > /etc/profile.d/vulkan.sh
grep -q venv/bin/activate /root/.bashrc || echo '. /workspace/venv/bin/activate' >> /root/.bashrc
id carla >/dev/null 2>&1 || useradd -m carla   # CarlaUE4 refuses to run as root
chown -R carla /workspace/carla
echo 'setup ok'
EOF
chmod +x /workspace/setup_pod.sh
/workspace/setup_pod.sh
```

Script làm 4 việc:

1. Cài thư viện Vulkan (CARLA render bằng Vulkan).
2. **Trỏ Vulkan sang driver EGL của NVIDIA.** Pod không có màn hình, driver mặc định (GLX) lỗi và Vulkan rơi về render bằng CPU (`llvmpipe`), rất chậm.
3. Tự bật venv mỗi khi mở terminal.
4. Tạo user `carla`, vì CARLA từ chối chạy bằng `root`.

### 5.6. Kiểm tra

```bash
VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json vulkaninfo --summary 2>/dev/null | grep deviceName
# phải thấy: deviceName = NVIDIA GeForce RTX 3090   (thấy llvmpipe là sai)

cd /workspace/TwinDrive && /workspace/venv/bin/python -m pytest tests -q
# 10 passed
```

## Bước 6. Khai báo Pod trong SSH config trên máy bạn

Để VS Code nhận Pod bằng một cái tên ngắn, thêm vào file SSH config:

- Windows: `C:\Users\<ban>\.ssh\config`
- macOS / Linux: `~/.ssh/config`

(Chưa có file thì tạo mới, không có đuôi.)

```
Host twindrive-pod
    HostName <IP>
    Port <PORT>
    User root
    IdentityFile ~/.ssh/id_ed25519
    ServerAliveInterval 30
```

`<IP>` và `<PORT>` lấy từ lệnh SSH trực tiếp ở Bước 4. Thử lại bằng tên ngắn:

```bash
ssh twindrive-pod
```

## Bước 7. Kết nối VS Code qua Remote-SSH

1. Trong VS Code, cài extension **Remote - SSH** (của Microsoft, id `ms-vscode-remote.remote-ssh`).
2. Nhấn `F1` (hoặc `Ctrl+Shift+P`) → gõ **Remote-SSH: Connect to Host...** → chọn `twindrive-pod`.
3. Nếu hỏi hệ điều hành của máy remote, chọn **Linux**. Lần đầu VS Code tự cài VS Code Server lên Pod (~1 phút).
4. Góc trái dưới hiện **SSH: twindrive-pod** là đã vào được.
5. **File → Open Folder** → nhập `/workspace/TwinDrive` → OK.
6. Cài extension **Python** cho phía remote: mở tab Extensions, tìm Python, bấm **Install in SSH: twindrive-pod**.
7. Chọn interpreter: `F1` → **Python: Select Interpreter** → **Enter interpreter path** → nhập `/workspace/venv/bin/python`.

Từ đây, mọi file bạn mở, terminal (`` Ctrl+` ``), nút Run, Debug và Test đều chạy trên Pod, dùng GPU của Pod.

## Bước 8. Chạy CARLA và thử kết nối

Trong terminal VS Code (đang ở trên Pod):

```bash
# Bật CARLA server ở chế độ không màn hình, chạy nền bằng user carla
su carla -c 'cd /workspace/carla && VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json nohup ./CarlaUE4.sh -RenderOffScreen -nosound -quality-level=Low > /tmp/carla.log 2>&1 &'

# Chờ ~20 giây cho server lên, rồi kiểm tra
sleep 20
python -c "import carla; c=carla.Client('localhost',2000); c.set_timeout(20); print(c.get_server_version(), c.get_world().get_map().name)"
# 0.9.16 Carla/Maps/Town10HD_Opt

nvidia-smi    # CarlaUE4-Linux-Shipping dùng ~5 GB VRAM
```

Tắt CARLA: `pkill -f CarlaUE4`.

Chạy code TwinDrive với dữ liệu thật: xem [PHASE_1.md](PHASE_1.md), dataroot là `/workspace/data/nuscenes`:

```bash
cd /workspace/TwinDrive
python convert.py --dataroot /workspace/data/nuscenes --scene scene-0061 ...
```

---

## Hằng ngày: sau khi Start lại Pod

1. Console → Pod → **Start**.
2. Xem lại lệnh SSH trực tiếp ở **Connect**. **IP và PORT có thể đổi** sau mỗi lần Start: sửa `HostName` và `Port` trong `~/.ssh/config` cho khớp.
3. Kết nối VS Code như Bước 7 (mục 2).
4. Trong terminal VS Code:

   ```bash
   /workspace/setup_pod.sh      # ~5 giây
   ```

   Mở terminal mới để venv tự bật, rồi bật CARLA như Bước 8.

## Chi phí: Stop hay Terminate

| Thao tác | Mất gì | Còn tính tiền |
| --- | --- | --- |
| **Stop** | GPU được trả lại; mất apt, user, file ngoài `/workspace` | Phí lưu volume disk (nhỏ, tính theo GB/tháng) |
| **Terminate** | **Mất toàn bộ**, kể cả `/workspace` | Không |

- Pod đang Running tính tiền theo giờ kể cả khi bạn không làm gì. **Xong việc thì Stop.**
- Community Cloud: sau khi Stop, máy đó có thể đã cho người khác thuê hết GPU, Start lại sẽ báo không đủ GPU. Code luôn giữ trên git; dữ liệu quan trọng (kết quả render) nên sao lưu ra ngoài Pod.

## Dùng chung một Pod cho nhiều người

- Cách ổn định: mỗi người thêm public key của mình vào **Settings → SSH Public Keys** của tài khoản Runpod sở hữu Pod (mỗi key một dòng), rồi restart Pod.
- Thêm tạm không cần restart (mất khi restart): người đã vào được Pod chạy

  ```bash
  echo 'ssh-ed25519 AAAA... ten-dong-doi' >> /root/.ssh/authorized_keys
  ```

- Mọi người đều đăng nhập bằng `root` và chung GPU: chỉ chạy **một** CARLA server mỗi lúc (cổng 2000), báo nhau trước khi tắt server.

## Xử lý lỗi

| Triệu chứng | Nguyên nhân | Cách sửa |
| --- | --- | --- |
| `Permission denied (publickey)` | Pod chưa có public key của bạn, hoặc sai file key | Kiểm tra Bước 2; key thêm sau khi Pod chạy cần restart Pod hoặc thêm tạm vào `authorized_keys`. Kiểm tra `-i` trỏ đúng private key |
| `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED` | Pod mới hoặc IP/port đã đổi | `ssh-keygen -R "[<IP>]:<PORT>"` rồi kết nối lại |
| VS Code báo `Could not establish connection` | Đang dùng lệnh proxy `ssh.runpod.io` | Dùng SSH trực tiếp `root@<IP> -p <PORT>` (Bước 4, Bước 6) |
| VS Code treo ở "Setting up SSH host" | Pod vừa Start, SSH server chưa lên | Chờ 30 giây, thử lại; hoặc kiểm tra `ssh twindrive-pod` trong terminal trước |
| `vulkaninfo` thấy `llvmpipe` | Chưa trỏ Vulkan sang EGL | Chạy `/workspace/setup_pod.sh`; luôn bật CARLA kèm `VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json` |
| CARLA thoát ngay, log có `Refusing to run with root privileges` | Chạy bằng root | Bật qua `su carla -c '...'` như Bước 8 |
| `ModuleNotFoundError: No module named 'carla'` | Đang dùng Python hệ thống, không phải venv | `source /workspace/venv/bin/activate`; trong VS Code chọn interpreter `/workspace/venv/bin/python` |
| `time-out of 20000ms while waiting for the simulator` | CARLA chưa lên xong hoặc đã chết | `tail /tmp/carla.log`; `nvidia-smi` xem có `CarlaUE4` không; chờ thêm hoặc bật lại |
| Start Pod báo không đủ GPU | Host Community đã hết GPU trống | Chờ rồi thử lại, hoặc tạo Pod mới và làm lại Bước 5 |
