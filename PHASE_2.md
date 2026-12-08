# Phase 2: Replay trong CARLA, tóm tắt để làm tiếp

Phase 2 trong [PLAN.md](PLAN.md): phát lại một scene nuScenes trong CARLA và đo cảnh dựng lại khớp thật đến đâu (metric nhóm A).
**Trạng thái:** chạy được trên scene-0061 (Town10HD, CARLA 0.9.16, RTX 3090). Đã có: anchor, nội suy, `ground_snap`, sai số keyframe, BEV IoU, penetration, off-road. `refine_traj` đã thử và **không dùng** (kém hơn nội suy).
Commit `dba5f12` → `b312621`, nhánh `phase2-replay` (chưa merge vào `main`).

## File

| File | Vai trò |
| --- | --- |
| `replay.py` | Chạy replay trên server CARLA, đo metric, ghi CSV / JSON / video |
| `refine.py` | Thử nghiệm `refine_traj` bằng LiDAR + radar và bài kiểm tra "giấu keyframe". Không nằm trong pipeline |
| `convert.py` | Thêm phần toán của Phase 2 (xem bảng API) |
| `tests/test_convert.py`, `tests/test_refine.py` | Unit test, không cần CARLA |

## Luồng chạy của `replay.py`

1. `convert_scene` → track của mọi vật ở **ego0** (quy ước nuScenes); `ego_track` → pose ego ở mỗi sweep LiDAR 20 Hz.
2. **Chọn anchor** (chỗ đặt ego0 trên map CARLA), xem mục Anchor bên dưới.
3. **`ground_snap`**: bắn tia xuống mặt đất CARLA tại từng keyframe, dịch `z` của box.
4. Spawn một actor cho mỗi instance (physics tắt), đỗ sẵn ở `z = 1000`. Server chuyển sang synchronous, `DT = 0.05 s`; `finally` luôn trả lại setting cũ, kể cả khi crash.
5. Mỗi tick: `pose_at` (lerp vị trí + SLERP quaternion) → `to_carla` → `local_to_world` theo anchor → `ApplyTransform` gửi theo batch. Vật chưa xuất hiện hoặc đã đi khỏi cảnh thì đưa về chỗ đỗ.
6. Tại tick trùng keyframe: đọc lại transform → `from_carla` → so với annotation gốc; đo khe hở với mặt đất, BEV IoU, off-road, penetration.

Từ Phase 3, mỗi tick ứng với đúng một sweep LiDAR thật (thay cho lưới 0.05 s cộng thêm các keyframe), để bước thời gian của sim khớp thời gian thật.

## Các phát hiện quan trọng

1. **ego0 phải bỏ pitch/roll (`level()`).** Ego đầu tiên của scene-0061 nghiêng 0.6° / −1.2°. Nếu giữ nguyên, cả cảnh nghiêng theo và sau 5 s ego đã lơ lửng 0.44 m.
2. **nuScenes giữ `z` của ego = 0, nhưng box mang cao độ thật của đường dốc.** Trên map CARLA phẳng, khoảng 50% vật lơ lửng hoặc lún quá 0.3 m. `ground_snap` sửa được, nhưng có 21 vật (chủ yếu người đi bộ, lệch sâu nhất −1.86 m) có lẽ đứng trên cầu hoặc bậc thang ngoài đời thật nên bị kéo xuống mặt đường.
3. **`refine_traj` không đáng làm.** Giấu mỗi keyframe thứ hai rồi đo trên 10 scene mini (vật đang chạy): nội suy sai trung bình 0.038 m với người, 0.121 m với xe con; sau refine thì 0.059 m và 0.138 m. Tâm của đám điểm LiDAR nhiễu hơn sai số nội suy.
4. **BEV IoU thấp ở người đi bộ (0.22) và barrier (0.33) là do asset**, không phải do vị trí. Walker CARLA chỉ rộng 0.38–0.5 m vuông, trong khi box nuScenes là 0.67×0.74 m. CARLA chỉ có 1 barrier, 1.21×0.38 m, so với nhãn 2.07×0.64 m. Sửa bằng `asset_mode=proxy` (Phase 4).
5. **Off-road còn cao ở truck/bus** vì Town10 khác đường thật; cần `map_mode=osm` (Phase 4).

## Anchor

- `--anchor-mode objects` (mặc định): raster các làn Driving của map thành lưới 0.5 m. Thử mọi waypoint cách nhau 1 m (quay theo hướng làn) làm anchor, chấm điểm = ½ tỉ lệ quỹ đạo ego nằm trên làn + ½ tỉ lệ keyframe xe nằm trên làn. Anchor được chọn đo lại bằng `get_waypoint`.
- `--anchor-mode ego` (baseline): chọn spawn point giữ quỹ đạo ego trên làn nhiều nhất. `--anchor N` ép dùng spawn point N.
- Trung bình 10 scene mini: keyframe xe nằm trên làn tăng từ 35% lên 59%, quỹ đạo ego từ 84% lên 92%.

## Cờ (pilot là mặc định, baseline thì bật cờ)

| Cờ | Baseline | Pilot |
| --- | --- | --- |
| `--no-interpolate` | giữ pose keyframe gần nhất | lerp + SLERP |
| `--no-match-size` | blueprint đầu tiên của nhóm | blueprint có kích thước gần nhất |
| `--no-ground-snap` | giữ `z` của nuScenes | dịch xuống mặt đất CARLA |
| `--anchor-mode ego` | spawn point theo ego | lưới làn theo ego + xe |

Cờ khác: `--max-seconds`, `--no-video`, `--out`, cùng `--rig` và `--no-depth` của Phase 3.

## Kết quả scene-0061 (19 s, 223 instance, bỏ 4)

| Metric | Baseline | Pilot |
| --- | --- | --- |
| Sai số tại keyframe (x/y, góc quay) | 0 | 0; phần `z` = độ dịch `ground_snap` (trung vị 0.27 m) |
| Khe hở với mặt đất (trung vị) | 0.23–0.43 m | 0.0 m |
| Vật lơ lửng / lún > 0.3 m | 41–89% | 0% |
| BEV IoU: xe con / truck / cone | 0.72 / 0.59 / 0.28 | 0.94 / 0.83 / 0.79 |
| Penetration mới (cặp box chồng nhau) | 39 box, 5 cặp | 0 |
| Off-road: xe con / xe đạp / xe máy | 47 / 100 / 59% | 21 / 9 / 0% |
| Ego nằm trên làn | 100% | 100% |

## API mới trong `convert.py`

| Hàm | Làm gì |
| --- | --- |
| `level(quat)` | Chỉ giữ yaw của quaternion (cho ego0) |
| `slerp(q0, q1, a)`, `pose_at(track, t, interpolate)` | Nội suy track, trả `None` khi `t` nằm ngoài track |
| `local_to_world(...)` / `world_to_local(...)` | Pose tương đối ego0 ↔ world CARLA theo anchor |
| `ego_track(nusc, scene_token)` | Pose ego (gốc trục sau) ở mỗi sweep LIDAR_TOP |
| `blueprint_size`, `bev_iou`, `overlaps` | BEV IoU và penetration; dùng `cv2.intersectConvexConvex` |
| `lane_grid`, `on_grid`, `anchor_score` | Lưới làn để chấm anchor |

## Output (`out/replay/<scene>/`)

- `replay_errors.csv`: mỗi box tại mỗi keyframe, gồm `center_err_m`, `rot_err_deg`, `bev_iou`, `ground_gap_m`, `snap_dz_m`, `off_road`.
- `summary.json`: anchor, % nằm trên làn, `penetration` (cặp mới so với annotation, kèm 10 ca nặng nhất), `per_category`.
- `replay.mp4`: H.264, góc chase + góc từ trên xuống.

## Cách chạy

```bash
python -m pytest tests -q

# trên Pod, CARLA đang chạy
python replay.py --dataroot /workspace/data/nuscenes --scene scene-0061 --catalog blueprints.json \
    --out out/replay/pilot
python replay.py ... --no-interpolate --no-match-size --no-ground-snap --anchor-mode ego --out out/replay/baseline

# kiểm tra refine_traj (không cần CARLA)
python refine.py --dataroot /workspace/data/nuscenes --scene scene-0061 --catalog blueprints.json
```

## Lưu ý khi sửa

- `gt_tracks` giữ annotation gốc để đo sai số, còn `items` chứa track đã `ground_snap`. Đừng đo sai số trên track đã snap.
- Barrier: luôn truyền `yaw_offset(category)` vào cả `to_carla` lẫn `from_carla`.
- Sai số keyframe = 0 chỉ chứng minh converter không có bug, chưa chứng minh cảnh giống thật.
- Server CARLA dùng chung: không đổi map (`load_world`) khi chưa báo team.

## Chưa làm

- Xe chưa nghiêng theo dốc đường (`ground_snap` chỉ dịch `z`).
- Chưa thử map nào khác ngoài Town10HD.
- Penetration mới chỉ đo tại keyframe; chưa đo vật xuyên nhà / tường.
- Chưa đo 3D IoU.
- Chưa có `config.yaml`; cờ vẫn truyền qua CLI.
- Trọng số anchor 50/50 giữa ego và xe là tự chọn: ở 2/10 scene, ego bị đổi bớt để giữ xe trên làn.
