# Phase 3: Rig cảm biến, tóm tắt để làm tiếp

Phase 3 trong [PLAN.md](PLAN.md): đặt 6 camera + LiDAR + 5 radar giống xe thật (hoặc theo rig của khách), ghi dữ liệu, chấm metric nhóm B.
**Trạng thái:** chạy được trên scene-0061 qua `replay.py --rig nuscenes` (194 s, 39 keyframe, 319 MB dữ liệu). Test 6 camera và test cột mốc đều pass.
Commit `233e8b4`, nhánh `phase2-replay` (đã merge vào `main`). Trên nhánh `carla-1.0`: chạy được với CARLA 1.0 và đã replay đủ 10 scene mini (xem mục "Kết quả CARLA 1.0 trên cả 10 scene mini" bên dưới).

## File

| File | Vai trò |
| --- | --- |
| `rig.py` | Dựng rig từ `calibrated_sensor`, toán chiếu, giải mã ảnh CARLA, class `Sensors`, `record_keyframe` (lưu dữ liệu và tính metric), `--check` (test cột mốc) |
| `replay.py` | Cờ `--rig nuscenes\|<file.json>` và `--no-depth` |
| `refine.py` | `track_velocity` dùng sai phân một phía ở hai đầu track; `radar_points` dùng lại để lấy radar thật |
| `tests/test_rig.py` | Test 6 camera thật, giải mã ảnh, 2D box, radar |

## Rig file (JSON)

Đây là thứ khách đổi khi muốn dùng bộ sensor khác. Pose tính trong **hệ ego CARLA**: gốc = gốc ego nuScenes (giữa trục sau, sát mặt đất), x tiến, y phải, z lên; góc quay `(pitch, yaw, roll)` theo độ.

```json
{"cameras": [{"name", "width", "height", "fov", "location", "rotation"}],
 "lidars":  [{"name", "location", "rotation", "attributes": {...}}],
 "radars":  [{"name", "location", "rotation", "attributes": {...}}]}
```

Rig dựng từ nuScenes có thêm `intrinsic` và `nuscenes` (extrinsic thật) để tính IoU so với GT. Rig của khách không có hai trường này thì cột `iou_gt` bỏ trống.

## Toán

- **Camera:** `R_carla = S @ R_cam @ B`, với `B = [[0,1,0],[0,0,-1],[1,0,0]]` (camera nuScenes: x phải, y xuống, z tới; camera CARLA: x tới, y phải, z lên). `fov = 2·atan(W / (2·fx))`.
- **LiDAR / radar:** `R_carla = S @ R @ S` (chỉ đổi tay trái/phải). Vị trí lắp: `S @ t`.
- **Pose sensor trên world:** `ego_world_matrix(pose ego) @ transform_matrix(mount)`.
- CARLA luôn đặt principal point ở giữa ảnh. nuScenes lệch vài đến vài chục px (CAM_FRONT: cx ≈ 816, cy ≈ 491). Phần lệch này **ghi lại, không chỉnh**.

## Cách sensor chạy trong replay

- **Không spawn actor ego**: thân xe sẽ lọt vào camera và LiDAR. Mọi sensor (kể cả camera video) là actor tự do, mỗi tick được `ApplyTransform` theo pose ego.
- Mỗi tick ứng với đúng một sweep LiDAR thật (20 Hz, chứa các keyframe), để `DT` của sim khớp thời gian thật. Radar CARLA tự tính vận tốc của chính nó từ vị trí ở tick trước.
- Sensor phát dữ liệu ở mọi tick; `Sensors.collect(frame)` lấy hết, nhưng chỉ keyframe mới được lưu và chấm điểm.

## Hành vi của CARLA 0.9.16 đã đo

| Hành vi | Hệ quả trong code |
| --- | --- |
| Ảnh instance: R = semantic tag, **actor id = G + 256·B** | `decode_instance`, có test. CARLA 1.0 ghi id của engine (`AActor::GetUniqueID()`, Python không đọc được) thay cho actor id: `rig.instance_ids` đưa lần lượt từng actor ra trước một camera và đọc lại id, chạy được cho cả hai bản |
| LiDAR trả `x, y, z, intensity` trong hệ sensor | `record_keyframe` chuyển sang world rồi sang ego0 |
| Radar trả `[velocity, azimuth, altitude, depth]`, tiến lại gần thì vận tốc âm | `radar_xyz` |
| **Actor dịch bằng transform luôn có vận tốc = 0** với radar | Vật đang chạy bị radar coi là đứng yên → thêm cột `v_track` |
| Actor **mới spawn** chỉ render bánh xe trong 2 frame đầu | Sau khi spawn, tick khởi động 3 lần |
| Sensor nhảy từ chỗ đỗ về xe ego ở tick đầu → radar ra vận tốc hàng trăm m/s | Đặt sensor ở pose ego đầu tiên trước khi tick khởi động |
| 700k điểm/s chỉ cho 0.5 lần số điểm thật trên mỗi vật | Dùng 1.39 M điểm/s. Lý do thật (kiểm tra 10/12/2026): CARLA mặc định bỏ ngẫu nhiên 45% số điểm (`dropoff_general_rate`) và thêm một lớp bỏ theo cường độ, nên 1.39 M tia còn khoảng 36k điểm mỗi sweep, gần với nuScenes (~35k). Không phải do mô phỏng dual return |

## Output (`out/replay/<scene>/`)

- `rig.json`: rig đã dùng.
- `actors.json`: `instance id → instance_token, category, blueprint, actor_id` (theo label spec). Instance id là số `G + 256·B` trong `<CAM>_inst.png`. Trên CARLA 0.9.16 số này bằng `actor_id`; trên 1.0 thì khác (xem `rig.instance_ids`).
- `sensors/t<giây>/`: dữ liệu mỗi keyframe, hệ tọa độ = **hệ ego nuScenes tại thời điểm đó**:
  - `<CAM>.jpg`, `<CAM>_inst.png` (BGR thô của CARLA), `<CAM>_depth.png` (uint16, đơn vị cm).
  - `LIDAR_TOP.npy`: `[x, y, z, intensity]`.
  - `RADAR_*.npy`: `[x, y, z, v_raw, v_comp, v_track]`.
    - `v_raw`: vận tốc hướng tâm so với sensor, theo CARLA.
    - `v_comp`: cộng lại chuyển động của ego, tương đương `vx_comp`/`vy_comp` của nuScenes.
    - `v_track`: vận tốc hướng tâm lấy từ track của vật, chỉ có ở các điểm nằm trong box; NaN ở chỗ khác.
- `sensor_errors.csv`: mỗi vật tại mỗi keyframe, gồm số điểm LiDAR/radar của CARLA và của dữ liệu thật, vận tốc radar.
- `sensor_2d.csv`: mỗi vật trên mỗi camera, gồm `mask_px`, `iou_carla`, `iou_gt`, `iou_gt_centered`.
- `summary.json → sensors`: các con số tổng hợp.

## Metric nhóm B và kết quả scene-0061

| Metric | Cách đo | Kết quả |
| --- | --- | --- |
| 2D IoU (CARLA) | bbox của mask so với box actor chiếu bằng intrinsic CARLA | 0.74 (mask ≥ 2000 px: 0.83) → pose và calibration đúng |
| 2D IoU (GT) | bbox của mask so với box GT chiếu bằng K thật | 0.13 (0.37) |
| 2D IoU (GT, K về giữa) | như trên nhưng principal point ở giữa ảnh | 0.30 (0.43); phần còn thiếu do `ground_snap`, hình xe khác box, che khuất |
| LiDAR point ratio | số điểm CARLA trong box ÷ `num_lidar_pts` | trung vị 1.0, \|log\| 0.61; bus 0.25 (chỉ có 1 mẫu bus) |
| Radar hit ratio | số điểm ÷ `num_radar_pts` | 0.67 |
| Vận tốc radar | trung vị vận tốc hướng tâm trong box, so với radar thật | vật đứng yên 0.11 m/s; vật chạy 2.5 m/s (`v_raw`/`v_comp`), 0.16 m/s (`v_track`) |

Chỉ tính các mask ≥ 100 px (theo label spec). Ratio được tính trên `(n+1)`.

## Kết quả CARLA 1.0 trên cả 10 scene mini (08/12/2026)

Chạy bằng `replay.py --rig nuscenes --catalog blueprints_carla1.json` trên Pod RTX 3090, Town10HD_Opt, mức `Epic`. Mỗi scene bật lại CARLA trước khi chạy (xem phần VRAM bên dưới). Ghép id ảnh instance được 100% actor ở cả 10 scene (`rig.instance_ids`). Scene-1094 và scene-1100 tự chạy ban đêm; scene-1077 ghi bản ban ngày (bản ban đêm cho số giống hệt).

| Scene | Ego trên làn % | Xe trên làn % | LiDAR ratio | Radar ratio | Lệch vận tốc radar, vật đứng yên (m/s) | 2D IoU CARLA (≥ 2000 px) | 2D IoU GT, K về giữa | BEV IoU ô tô | Ô tô off-road % | Cặp mới xuyên nhau |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0061 | 100 | 65 | 1.00 | 1.00 | 0.12 | 0.61 (0.80) | 0.35 | 0.93 | 21 | 4 |
| 0103 | 100 | 56 | 1.50 | 1.00 | 0.09 | 0.66 (0.72) | 0.49 | 0.92 | 42 | 2 |
| 0553 | 100 | 77 | 0.88 | 0.63 | 0.00 | 0.69 (0.69) | 0.34 | 0.93 | 21 | 0 |
| 0655 | 93 | 53 | 1.64 | 1.00 | 0.12 | 0.72 (0.76) | 0.59 | 0.94 | 47 | 0 |
| 0757 | 100 | 88 | 1.90 | 1.00 | 0.02 | 0.77 (0.77) | 0.45 | 0.97 | 17 | 0 |
| 0796 | 75 | 49 | 1.43 | 0.60 | 0.19 | 0.77 (0.79) | 0.47 | 0.95 | 48 | 0 |
| 0916 | 98 | 29 | 1.50 | 1.50 | 0.14 | 0.64 (0.70) | 0.43 | 0.92 | 81 | 4 |
| 1077 | 73 | 37 | 1.46 | 1.00 | 0.28 | 0.81 (0.83) | 0.55 | 0.93 | 61 | 0 |
| 1094 (đêm) | 85 | 58 | 1.50 | 1.25 | 0.18 | 0.60 (0.73) | 0.45 | 0.94 | 34 | 1 |
| 1100 (đêm) | 100 | 76 | 1.80 | 1.33 | 0.00 | 0.66 (0.70) | 0.33 | 0.92 | 13 | 1 |
| **Trung vị** | 99 | 57 | **1.50** | **1.00** | **0.12** | **0.68 (0.74)** | **0.45** | **0.93** | 38 | 12 cặp tổng |

Các ratio và vận tốc là trung vị theo vật trong từng scene. Off-road tính trên các box ô tô ở keyframe.

Nhận xét:

- **Ổn định qua các scene:** radar ratio (trung vị 1.0), BEV IoU ô tô (0.92–0.97) và 2D IoU CARLA với mask lớn (0.69–0.83). Pose và calibration đúng ở mọi scene.
- **LiDAR trên 1.0 cho dư điểm:** ratio từ 0.88 đến 1.90, trung vị 1.5; trên 0.9.16, scene-0061 có trung vị 1.0. Chưa rõ do LiDAR, mesh hay Town 10 làm lại.
- **Off-road ô tô dao động mạnh (13–81%)** và tỉ lệ xe nằm trên làn thấp ở 0916 (bãi đỗ xe) và 1077 (đường lớn Singapore). Lý do là đường thật không khớp Town 10, không phải lỗi replay. Đây là việc của `map_mode=osm` ở Phase 4.
- **2D IoU so với GT thấp (0.33–0.59)** vì hình xe CARLA khác box nhãn, `ground_snap` và che khuất; đã giải thích ở bảng scene-0061 phía trên.

Ngưỡng pass **đề xuất** cho nhóm B, lấy từ scene kém nhất trừ đi một khoảng dư. Ngưỡng này chưa được team chốt:

| Metric | Ngưỡng đề xuất | Scene kém nhất |
| --- | --- | --- |
| 2D IoU CARLA, mask ≥ 2000 px | ≥ 0.65 | 0.69 |
| LiDAR ratio (trung vị) | 0.5 – 2.0 | 0.88 / 1.90 |
| Radar ratio (trung vị) | 0.5 – 2.0 | 0.60 / 1.50 |
| Lệch vận tốc radar, vật đứng yên | ≤ 0.3 m/s | 0.28 |
| BEV IoU ô tô | ≥ 0.9 | 0.92 |

**VRAM:** ở mức `Epic`, rig 6 camera × (RGB, instance, depth) dùng tới 22.4–24.1 GB trên card 24 GB, gần như không phụ thuộc số actor. Một server chạy liền 8 lần replay đã hết VRAM ở scene-0655 (Vulkan `Out Of Memory`, server sập). Với rig này nên bật lại CARLA trước mỗi scene, hoặc dùng `--no-depth` hay `-quality-level=High`.

## Cách chạy

```bash
python -m pytest tests -q                 # 33 test; test 6 camera đọc data/nuscenes/v1.0-mini nếu có, không thì skip

# trên Pod, CARLA đang chạy
python rig.py --dataroot /workspace/data/nuscenes --scene scene-0061 --check [--dump /tmp/lm] [--out rig.json]
python replay.py --dataroot /workspace/data/nuscenes --scene scene-0061 --catalog blueprints.json \
    --rig nuscenes --out out/replay/phase3 [--no-depth] [--max-seconds 2]
```

`rig.py --check` có hai phần: so mount của 6 camera với `carla.Transform.get_matrix()` (lệch < 6e-8), và đặt một xe cách 10 m trên trục quang của từng camera (tâm mask lệch ≤ 5 px, IoU khoảng 0.69). IoU bị chặn ở đó vì mặt trước của box 3D lớn hơn hình dáng thật của xe.

## Chưa làm

- FID / KID: 39 ảnh mỗi camera là quá ít, để Phase 6.
- Chamfer nền: cần map mức B (Phase 4).
- Radar đang là một hình nón 120° / 100 m; ARS 408 thật có hai chế độ (gần ±60° / 70 m, xa ±9° / 250 m).
- Ngưỡng pass cho nhóm B: đã có đề xuất từ 10 scene trên CARLA 1.0 (xem bảng ở trên), cần team chốt.
- Thời điểm chụp của camera nuScenes lệch so với sweep LiDAR, chưa mô phỏng.
- Dữ liệu chỉ lưu ở keyframe (2 Hz), dù sensor chạy 20 Hz.
- Chưa ai xem tận mắt ảnh trong `sensors/`.

## Việc tiếp theo (Phase 4)

1. `asset_mode=proxy` cho người đi bộ, barrier và bus: IoU (BEV và 2D) và point ratio của các nhóm này đang bị kéo xuống vì asset.
2. `map_mode=osm` để giảm off-road của truck/bus và có Chamfer.
3. ~~Chạy `--rig nuscenes` trên 2–3 scene nữa để đặt ngưỡng pass cho nhóm B.~~ Đã chạy đủ 10 scene trên CARLA 1.0; còn việc chốt ngưỡng.
