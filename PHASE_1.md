# Phase 1: Converter, tóm tắt để làm tiếp

Phase 1 trong [PLAN.md](PLAN.md): đổi annotation nuScenes thành transform cho actor CARLA.
**Trạng thái:** code xong, 10/10 unit test pass trên laptop (không cần CARLA, GPU hay nuscenes-devkit). Chưa chạy với dữ liệu nuScenes thật hay CARLA thật.
Commit `6f535e9`, nhánh `main`.

## File

| File                    | Vai trò                                                                                         |
| ----------------------- | ----------------------------------------------------------------------------------------------- |
| `convert.py`            | Toàn bộ toán và hàm `convert_scene`                                                             |
| `tests/test_convert.py` | Unit test                                                                                       |
| `dump_blueprints.py`    | Sinh `blueprints.json` (kích thước bbox từng blueprint) từ server CARLA. **Chưa chạy lần nào.** |

## Quy ước hệ trục

- **nuScenes (global / ego):** tay phải, x tiến, y trái, z lên. Quaternion `[w, x, y, z]`. `size = [width, length, height]`.
- **ego0:** hệ ego của sample đầu tiên trong scene (lấy ego pose qua `LIDAR_TOP`), **chỉ giữ yaw** (`level()`): global nuScenes nằm ngang, còn pitch/roll của ego đầu tiên sẽ làm nghiêng cả cảnh khi đặt lên map CARLA phẳng.
- **CARLA:** tay trái, x tiến, y phải, z lên. `Rotation(pitch, yaw, roll)` tính bằng độ. Blueprint `extent` là nửa kích thước (x = dài, y = rộng, z = cao).
- Đổi nuScenes → CARLA: điểm `p → S·p`, ma trận quay `R → S·R·S`, với `S = diag(1, −1, 1)`.

## API trong `convert.py`

| Hàm                                                                           | Làm gì                                                                                                                                  |
| ----------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `global_to_ego0(center, quat, ego_t, ego_q)` / `ego0_to_global(...)`          | Bước 1 của plan và phép ngược                                                                                                           |
| `to_carla(center, quat, bbox_location, yaw_offset)` → `(origin, (pitch, yaw, roll))` | Bước 2–3: tâm box ở ego0 → origin actor CARLA. Trừ `R·bbox.location`. `yaw_offset = yaw_offset(category)`                          |
| `from_carla(location, rotation, bbox_location, yaw_offset)` → `(center, quat)` | Ngược của `to_carla`, trả lại đúng box nuScenes. Dùng ở Phase 2 bước 6 để đo sai số                                                   |
| `carla_rotation_matrix(p, y, r)` / `carla_euler(R)`                           | Ma trận quay giống `carla.Transform.get_matrix()` và phép ngược. Không dùng scipy (scipy giả định tay phải). Phase 3 dùng lại được      |
| `pick_blueprint(category, size, catalog, match_size)`                         | Bước 4–5: `match_size=True` (pilot) chọn blueprint có kích thước gần nhất; `False` (baseline) lấy blueprint đầu tiên theo id trong nhóm |
| `convert_scene(nusc, scene_token, catalog, match_size)` → `(tracks, dropped)` | Chạy cả scene                                                                                                                           |

- `tracks = {instance_token: [(t, center_ego0, quat_ego0, size, category, blueprint_id)]}`. `t` tính bằng giây từ sample đầu. Vị trí và hướng **giữ ở ego0 theo quy ước nuScenes**, để Phase 2 lerp / SLERP ở đó rồi mới gọi `to_carla` mỗi tick.
- `dropped = [{instance_token, category, reason}]`, mỗi instance bị bỏ chỉ ghi một lần.
- `nusc` chỉ cần có `.get(table, token)`, nên dùng được cả đối tượng `NuScenes` thật lẫn stub trong test.
- Mỗi instance được chọn blueprint **một lần** ở lần xuất hiện đầu và giữ nguyên suốt scene.
- **Barrier xoay 90°:** nuScenes đo chiều dài barrier theo trục y của box (`size` có `w > l`, scene-0061: trung vị 2.01 × 0.68 m), còn barrier CARLA dài theo trục x. `GROUP_YAW_OFFSET = {"barrier": 90}`: `to_carla`/`from_carla` xoay khung box sang khung actor, `pick_blueprint` so chiều x của blueprint với `w`. `tracks` vẫn giữ quat của box gốc; Phase 2 phải truyền `yaw_offset(category)` vào cả `to_carla` lẫn `from_carla`.

### Ánh xạ category → nhóm blueprint (`CATEGORY_GROUP`)

car, police → `car`; ambulance → `van`; truck → `truck`; bus.rigid/bendy → `bus`; motorcycle, bicycle; 4 loại pedestrian → `pedestrian`; trafficcone → `cone`; barrier → `barrier`.
**Bị bỏ:** trailer, construction, debris, pushable_pullable, bicycle_rack, animal, stroller, wheelchair, personal_mobility. Một nhóm có trong bảng mà `blueprints.json` không có blueprint nào thì instance cũng bị bỏ.

### Định dạng `blueprints.json`

```json
{"car": [{"id": "vehicle.tesla.model3", "extent": [x, y, z], "location": [x, y, z]}], "...": []}
```

`location` là `actor.bounding_box.location`. Phải đo bằng cách spawn actor, vì blueprint chưa spawn không có bbox. `dump_blueprints.py` nhóm xe theo thuộc tính `base_type`, người theo `walker.pedestrian.*`, cone / barrier theo `static.prop.trafficcone*` / `static.prop.streetbarrier*`.

## Cách chạy

```bash
python -m pytest tests -q                      # 10 test, ~0.5 s

# trên máy có CARLA đang chạy
python dump_blueprints.py --out blueprints.json

# trên máy có nuScenes (cần nuscenes-devkit, nên dùng Python 3.10–3.12)
python convert.py --dataroot <nuscenes> --scene scene-0061 \
    --catalog blueprints.json --out scene-0061.json [--no-match-size]
```

## Unit test

- 4 test bắt buộc của plan: round-trip 1000 box ngẫu nhiên (global → ego0 → CARLA → ngược lại, sai số ≤ 1e-6); vật bên trái ego cho `y_carla < 0`; quay trái 90° cho `yaw = −90°`; `bbox.location.x ≠ 0` vẫn cho tâm đúng sau khi spawn.
- Test thêm: dấu pitch (ngóc đầu lên cho pitch > 0), `carla_euler` là phép ngược của `carla_rotation_matrix`, `convert_scene` trên dataset giả cho cả baseline lẫn pilot, category bị bỏ.

## Chưa làm / chưa kiểm chứng

- `carla_rotation_matrix` đã đối chiếu với mã nguồn `LibCarla/source/carla/geom/Transform.h` (`GetMatrix()`) của CARLA 0.9.16: khớp từng hạng tử. Chưa so số với `get_matrix()` trên server thật.
- `dump_blueprints.py` chưa chạy. Có thể một số blueprint không có `base_type`, hoặc tên prop cone / barrier khác trong 0.9.16; xem log `skip` khi chạy.
- Chưa có `config.yaml`; cờ `match_size` hiện truyền qua tham số hoặc `--no-match-size`.
- Chưa chạy trên nuScenes thật. Python 3.15 trên laptop có thể không cài được nuscenes-devkit.
- Ánh xạ ambulance → `van` là giả định, chưa kiểm tra CARLA có nhóm `van` hay không.

## Việc tiếp theo (Phase 2)

1. Chạy `dump_blueprints.py` trên máy CARLA, commit `blueprints.json`.
2. Chạy `convert.py` trên 1 scene mini, xem `dropped` có hợp lý không.
3. Viết `replay.py`: lerp vị trí + SLERP `quat_ego0` giữa keyframe (cờ `interpolate`), rồi `to_carla(..., bp["location"])` mỗi tick, sau đó cộng transform của anchor. Sai số đo bằng `from_carla`.
4. Thêm `config.yaml` để gom các cờ `match_size`, `ground_snap`, `interpolate`, `occlusion_filter`.
