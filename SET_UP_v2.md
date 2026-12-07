# SET_UP_v2: vào Pod TwinDrive đang có sẵn bằng VS Code

Dành cho thành viên team muốn làm việc trên Pod GPU chung của TwinDrive. Pod đã cài sẵn mọi thứ, bạn **không cần** tạo Pod hay cài lại gì. Muốn tự dựng một Pod mới từ đầu thì xem [SET_UP.md](SET_UP.md).

Thời gian: khoảng 10 phút.

## Pod có gì

| | |
| --- | --- |
| Tên Pod | `carla_t050` (Runpod, Community Cloud) |
| GPU | 1× RTX 3090, 24 GB VRAM |
| CARLA | 0.9.16 tại `/workspace/carla` |
| nuScenes | v1.0-mini tại `/workspace/data/nuscenes` (10 scene, có `scene-0061`) |
| Python | venv tại `/workspace/venv` (Python 3.11, cài theo [requirements.txt](requirements.txt), torch có CUDA) |
| Repo gốc | `/workspace/TwinDrive` (của người giữ Pod, **đừng sửa trực tiếp**) |

Pod đăng nhập bằng `root`, mọi người dùng chung. Chỉ `/workspace` còn lại sau khi Pod restart.

## Bước 1. Gửi SSH public key cho người giữ Pod

Trên máy bạn (PowerShell, macOS hay Linux đều được):

```bash
ssh-keygen -t ed25519 -C "ten-ban@twindrive"   # bỏ qua nếu đã có ~/.ssh/id_ed25519
cat ~/.ssh/id_ed25519.pub
```

Gửi **dòng `ssh-ed25519 AAAA...`** đó cho người giữ Pod. Đó là public key, gửi qua chat được. File không có đuôi `.pub` là private key: không gửi cho ai.

Người giữ Pod sẽ gửi lại cho bạn **IP** và **PORT** của Pod.

> **Người giữ Pod làm:** SSH vào Pod và chạy
>
> ```bash
> echo 'ssh-ed25519 AAAA... ten-dong-doi' >> /workspace/team_authorized_keys
> /workspace/setup_pod.sh
> ```
>
> Key có hiệu lực ngay, không cần restart. Vì key lưu trong `/workspace`, `setup_pod.sh` tự nạp lại sau mỗi lần restart.
> IP và PORT xem ở console Runpod → Pod `carla_t050` → **Connect** → dòng **SSH over exposed TCP** (`ssh root@<IP> -p <PORT>`).
> Gỡ quyền một người: xóa dòng của họ trong `/workspace/team_authorized_keys` và trong `/root/.ssh/authorized_keys`.

## Bước 2. Khai báo Pod trong SSH config

Mở (chưa có thì tạo) file:

- Windows: `C:\Users\<ban>\.ssh\config`
- macOS / Linux: `~/.ssh/config`

Thêm:

```
Host twindrive-pod
    HostName <IP>
    Port <PORT>
    User root
    IdentityFile ~/.ssh/id_ed25519
    ServerAliveInterval 30
```

Thử trong terminal:

```bash
ssh twindrive-pod
```

Lần đầu gõ `yes`. Thấy prompt `root@...` là vào được. Gõ `exit`.

## Bước 3. Kết nối VS Code

1. Cài extension **Remote - SSH** (`ms-vscode-remote.remote-ssh`).
2. `F1` → **Remote-SSH: Connect to Host...** → `twindrive-pod`. Nếu hỏi hệ điều hành, chọn **Linux**.
3. Góc trái dưới hiện **SSH: twindrive-pod** là được.

## Bước 4. Tạo thư mục làm việc riêng

Mọi người cùng là `root` trên một máy. Nếu hai người cùng sửa `/workspace/TwinDrive`, code sẽ đè lên nhau. Mỗi người clone một bản riêng.

Mở terminal trong VS Code (`` Ctrl+` ``), thay `<ten>` bằng tên bạn (không dấu, không cách):

```bash
mkdir -p /workspace/<ten> && cd /workspace/<ten>
git clone https://github.com/NGUYENTHANHDATHH/TwinDrive.git
cd TwinDrive
git config user.name  "Ten Cua Ban"      # chỉ cho repo này, KHÔNG dùng --global
git config user.email "email@cua.ban"
```

Không dùng `git config --global` trên Pod: máy dùng chung nên commit của người sau sẽ mang tên người trước.

Rồi trong VS Code:

1. **File → Open Folder** → `/workspace/<ten>/TwinDrive`.
2. Tab Extensions → **Python** → **Install in SSH: twindrive-pod**.
3. `F1` → **Python: Select Interpreter** → **Enter interpreter path** → `/workspace/venv/bin/python`.

Kiểm tra:

```bash
python -m pytest tests -q      # 10 passed
```

Push code: dùng terminal hoặc tab Source Control **trong VS Code**. VS Code chuyển tiếp đăng nhập GitHub từ máy bạn sang. **Không lưu token GitHub trên Pod**, vì mọi người trên Pod đều đọc được.

## Bước 5. Chạy CARLA server của riêng bạn

Mỗi người chạy một server riêng, trên **cổng riêng**. Nếu dùng chung một server, `load_world` hay đổi thời tiết của người này sẽ làm thay đổi cảnh của người kia.

| Cổng | Của |
| --- | --- |
| 2000 | Người giữ Pod |
| 2010 | Thành viên 2 |
| 2020 | Thành viên 3 |
| 2030 | Thành viên 4 |

Mỗi server dùng khoảng 5 GB VRAM. GPU 24 GB chạy được tối đa khoảng 4 server, nếu mỗi người không tải thêm model nào. Ghi tên mình vào bảng này (sửa file và commit) để tránh trùng cổng.

Bật server (ví dụ cổng 2010):

```bash
PORT=2010
su carla -c "cd /workspace/carla && VK_ICD_FILENAMES=/workspace/nvidia_egl_icd.json nohup ./CarlaUE4.sh -RenderOffScreen -nosound -quality-level=Low -carla-rpc-port=$PORT > /tmp/carla$PORT.log 2>&1 &"
sleep 20
python -c "import carla; c=carla.Client('localhost',$PORT); c.set_timeout(20); print(c.get_server_version(), c.get_world().get_map().name)"
# 0.9.16 Carla/Maps/Town10HD_Opt
```

Trong code, nhớ dùng đúng cổng của bạn: `carla.Client('localhost', 2010)`.

Xem các server đang chạy và VRAM còn trống:

```bash
ps -eo pid,args | grep [C]arlaUE4-Linux-Shipping
nvidia-smi --query-gpu=memory.used,memory.total --format=csv
```

Tắt **server của bạn** (chỉ cổng của bạn, không đụng server người khác):

```bash
pkill -f "[c]arla-rpc-port=2010"
```

Server cổng 2000 bật không có `-carla-rpc-port`. Chỉ người giữ Pod tắt nó.

### Xem CARLA trên trình duyệt

Pod không có màn hình, nên dùng [carla_view.py](carla_view.py): đặt một camera theo góc nhìn spectator và phát hình lên trình duyệt, điều khiển bằng bàn phím.

```bash
# trên Pod (terminal VS Code), cổng HTTP riêng theo cổng CARLA của bạn: 2010 → 8010
python carla_view.py --port 2010 --http 8010
```

- Dùng VS Code Remote-SSH: VS Code tự chuyển tiếp cổng, bấm **Open in Browser** ở thông báo hiện ra (hoặc tab **Ports**).
- Dùng terminal thường: trên máy bạn chạy `ssh -N -L 8010:localhost:8010 twindrive-pod`, rồi mở <http://localhost:8010>.

Phím: `W/S` tiến lùi, `A/D` sang trái phải, `Q/E` xuống lên, mũi tên để quay, `+/-` đổi bước di chuyển. Mặc định 800×450, 8 khung/giây, JPEG chất lượng 45 (~0.7 MB/s), vừa với đường Việt Nam → Pod (~2 MB/s). Gửi nhiều hơn đường truyền chịu được thì hình bị dồn và trễ dần. Mạng tốt thì tăng `--width 1280 --height 720 --quality 70 --fps 15`.

Độ trễ khi bấm phím (~1 giây) đến từ khoảng cách tới Pod (Pod hiện ở Canada), không giảm được bằng cách đổi viewer.

Tắt bằng `Ctrl+C` hoặc `pkill -f "[c]arla_view.py --port 2010"`. Script tự xóa camera khỏi world khi tắt.

Viewer chỉ nghe trên `127.0.0.1` của Pod: phải xem qua SSH, không mở ra internet.

## Bước 6. Chạy code Phase 1

Dữ liệu dùng chung, **chỉ đọc**, không ghi vào `/workspace/data`. Ghi output vào thư mục của bạn.

```bash
cd /workspace/<ten>/TwinDrive
python dump_blueprints.py --help
python convert.py --dataroot /workspace/data/nuscenes --scene scene-0061 ...
```

Tham số đầy đủ và cách đọc kết quả: xem [PHASE_1.md](PHASE_1.md).

## Quy tắc dùng chung

- **Không `pip install` vào `/workspace/venv`** khi chưa báo team: venv dùng chung, đổi phiên bản gói sẽ làm hỏng code của người khác. Cần gói mới thì thêm vào `requirements.txt`, mở PR, rồi người giữ Pod cài.
- **Không sửa** `/workspace/carla`, `/workspace/data`, `/workspace/setup_pod.sh`.
- **Không Stop hay Terminate Pod.** Việc đó chỉ người giữ Pod làm. Pod tính tiền theo giờ (~$0.22/giờ) dù có ai dùng hay không, nên xong việc thì báo trong nhóm.
- Xong việc: tắt CARLA server của bạn (Bước 5).

## Sau khi Pod restart

Người giữ Pod sẽ báo. Khi đó:

1. **IP và PORT có thể đã đổi.** Lấy giá trị mới từ người giữ Pod, sửa `HostName` và `Port` trong `~/.ssh/config`.
2. Nếu SSH báo `REMOTE HOST IDENTIFICATION HAS CHANGED`: chạy `ssh-keygen -R "[<IP>]:<PORT>"` rồi kết nối lại.
3. Mở terminal mới trong VS Code là dùng tiếp được. Code của bạn trong `/workspace/<ten>` vẫn còn. CARLA server phải bật lại (Bước 5).

> **Người giữ Pod, sau mỗi lần Start:** chạy `/workspace/setup_pod.sh` trước khi báo team. Script cài lại Vulkan, user `carla`, venv tự bật, và nạp lại SSH key của cả team.

## Xử lý lỗi

| Triệu chứng | Cách sửa |
| --- | --- |
| `Permission denied (publickey)` | Key của bạn chưa được thêm (Bước 1), hoặc Pod vừa restart mà người giữ Pod chưa chạy `setup_pod.sh` |
| `Connection refused` / `timed out` | IP hoặc PORT cũ, hoặc Pod đang Stop. Hỏi người giữ Pod |
| VS Code báo `Could not establish connection` | Kiểm tra `ssh twindrive-pod` trong terminal trước. Không dùng địa chỉ `ssh.runpod.io` (kiểu proxy không chạy được với VS Code) |
| `ModuleNotFoundError: No module named 'carla'` | Chưa chọn interpreter `/workspace/venv/bin/python` (Bước 4), hoặc terminal mở trước khi chạy `setup_pod.sh`: gõ `source /workspace/venv/bin/activate` |
| `time-out ... while waiting for the simulator` | Server chưa lên hoặc sai cổng. `tail /tmp/carla<PORT>.log`; kiểm tra `carla.Client` dùng đúng cổng của bạn |
| CARLA thoát ngay, log có `Refusing to run with root privileges` | Phải bật qua `su carla -c "..."` như Bước 5 |
| CARLA báo hết bộ nhớ GPU hoặc crash khi bật | Đã đủ server. Xem `nvidia-smi`, báo nhóm, hoặc dùng chung server với ai đó |
| Server của bạn bỗng đổi map hoặc thời tiết | Có người đang dùng nhầm cổng của bạn. Kiểm tra lại bảng cổng |
