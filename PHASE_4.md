# Phase 4: Map thật (map_mode=osm), tóm tắt để làm tiếp

Phase 4 trong [PLAN.md](PLAN.md): thay Town 10 bằng mạng đường thật của nơi quay cảnh (mức B), rồi thêm vật thiếu bằng proxy asset.
**Trạng thái:** mức B chạy được trên cả 10 scene mini (CARLA 1.0, 08/12/2026). Mức C (nền LiDAR, Chamfer) và proxy asset chưa làm.
Commit `2aa93d8`, nhánh `carla-1.0`.

## Cách chạy

```bash
python replay.py --dataroot <nuscenes> --scene scene-0061 --catalog blueprints_carla1.json \
    --map-mode osm --out out/replay/osm
```

Mặc định vẫn là `--map-mode town` (Town10HD_Opt, anchor như Phase 2). Sau một lần chạy `osm`, server đang ở map `OpenDriveMap`: lần chạy `town` sau đó sẽ load lại Town 10. Mỗi scene chạy khoảng 1 phút 45 giây (không bật rig).

Output mỗi scene, ngoài các file như Phase 2: `map.osm` (dữ liệu OSM tải về, dùng lại ở lần chạy sau) và `map.xodr` (OpenDRIVE sinh ra). `summary.json` có thêm `map_mode` và `osm_anchor_shift_m`.

## Pipeline (`osm_world` và `osm_anchor` trong `replay.py`)

1. **Toạ độ:** lat/lon của ego0 lấy bằng `derive_latlon` của nuscenes-devkit (theo `REFERENCE_COORDINATES` của từng location).
2. **Tải OSM:** khung ±300 m quanh ego0 từ `api.openstreetmap.org/api/0.6/map`, User-Agent `twindrive-osm/0.1`.
3. **OSM → OpenDRIVE:** `carla.Osm2Odr.convert` với phép chiếu tmerc đặt gốc tại ego0 (`+proj=tmerc +lat_0=… +lon_0=…`), không offset, không căn giữa. Như vậy gốc map CARLA chính là ego0, chỉ còn quay theo yaw của ego0.
4. **Load map:** `generate_opendrive_world` (`vertex_distance` 2 m, `max_road_length` 50 m, `additional_width` 0.6 m, `smooth_junctions`, không tường). Timeout client nâng lên 600 s trong lúc tạo map.
5. **Tinh chỉnh anchor:** GPS nuScenes và OSM lệch nhau vài mét. Vì vậy thử dịch ±15 m (bước 1 m) và quay ±8° (bước 1°) quanh gốc. Điểm của mỗi thử nghiệm giống anchor Phase 2: ½ tỉ lệ quỹ đạo ego trên làn và ½ tỉ lệ keyframe xe trên làn. Khi hai thử nghiệm bằng điểm, chọn cái gần gốc hơn. Hàm dùng chung là `convert.best_shift` và `convert.anchor_points`. `z` lấy từ `get_waypoint`, sau đó `ground_snap` như cũ.

## Lưu ý kỹ thuật

| Vấn đề | Cách xử lý |
| --- | --- |
| Overpass API trả 406 (chặn User-Agent của Python), rồi 502; các mirror lỗi DB | Dùng API chính của OSM (`/api/0.6/map`), giới hạn 50 000 node, đủ cho khung ±300 m |
| `api.openstreetmap.org` từ chối User-Agent mặc định của `urllib` | Đặt User-Agent riêng, không chứa thông tin cá nhân |
| Server CARLA 1.0 chết (`std::out_of_range: unordered_map::at`) khi `generate_opendrive_world` | Do spawn đèn giao thông: tắt `generate_traffic_lights`. Map hiện **không có đèn** |
| `Map.geolocation_to_transform` (CARLA 1.0) trả về `Location`, không phải `Transform` | Không dùng trong code chính, chỉ ghi lại |
| Map OSM chỉ có mặt đường: không nhà, không cây, không vỉa hè | Đủ cho metric nhóm A. Ảnh camera trên map này không dùng được cho nhóm B |

## Kết quả trên 10 scene mini (08/12/2026)

So với lần chạy `town` của Phase 3 (`out/replay/carla1_ids`). Cùng phiên bản code, cùng catalog, chỉ khác map. **Off-road** chỉ tính xe (car, truck, bus, moto, trailer, construction, không tính xe đạp) tại keyframe. Cột moving / stopped / parked tách theo thuộc tính `vehicle.*` của nhãn nuScenes.

| Scene | Mô tả | Dịch anchor | Ego trên làn town → osm | Xe trên làn town → osm | Off-road xe town → osm | moving | stopped | parked |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0061 | ngã tư, rẽ trái | 4.0 m | 100 → 87% | 65 → 72% | 38 → **31%** | 57 → 16% | 41 → 26% | 0 → 100% |
| 0103 | nhiều người đi bộ | 6.3 m | 100 → 87% | 56 → 74% | 43 → **27%** | 4 → 8% | 14 → 0% | 54 → 35% |
| 0553 | chờ ở ngã tư | 15.0 m | 100 → 100% | 77 → 93% | 20 → **7%** | 39 → 17% | 11 → 0% | 0 → 0% |
| 0655 | bãi đỗ xe, bus nối | 9.5 m | 92 → 85% | 52 → 71% | 48 → **29%** | 34 → 23% | 14 → 0% | 50 → 30% |
| 0757 | ngã tư đông | 3.0 m | 100 → 98% | 88 → 97% | 13 → **3%** | 4 → 5% | 0 → 0% | 30 → 0% |
| 0796 | scooter, bus | 9.5 m | 75 → 85% | 49 → 60% | 51 → **40%** | 47 → 39% | 56 → 23% | 95 → 95% |
| 0916 | **bãi đỗ xe** | 17.5 m | 98 → **15%** | 29 → 32% | 70 → **68%** | 50 → 43% | 0 → 0% | 81 → 76% |
| 1077 | đêm, đường lớn | 4.5 m | 72 → 98% | 37 → 55% | 63 → **45%** | 63 → 45% | – | 50 → 0% |
| 1094 | đêm, sau mưa | 6.7 m | 85 → 88% | 58 → 48% | 39 → 50% | 40 → 29% | 37 → 57% | 38 → 85% |
| 1100 | đêm, người trên vỉa hè | 2.8 m | 100 → 100% | 76 → 61% | 24 → 39% | 22 → 36% | 0 → 17% | – |

**Tổng 10 scene (keyframe xe):**

| Trạng thái | town | osm |
| --- | --- | --- |
| moving (2704 box) | 40% | **31%** |
| stopped (1440 box) | 27% | **25%** |
| parked (4534 box) | 59% | **47%** |

- Trung bình tỉ lệ keyframe xe trên làn: 59% → 66%. Trung bình quỹ đạo ego trên làn: 92% → 84%. Nếu bỏ scene-0916 thì ego là 92% → 92%.
- Ego trên làn ở `town` cao hơn ở vài scene (0061, 0103: 100 → 87%) là điều dễ hiểu: anchor `town` được chọn trên cả map, tức là chọn đúng đoạn đường hợp với quỹ đạo, còn `osm` chỉ được dịch ±15 m quanh vị trí GPS.
- Không scene nào có box không tìm thấy mặt đất (`no_ground_pct` = 0).

### Nhận xét

1. **OSM giảm off-road xe ở 8/10 scene.** Xe đang chạy giảm từ 40% xuống 31%. Các scene giảm mạnh nhất là ngã tư (0553, 0757) và đường lớn (1077): ở đó OSM có đúng số làn và hướng đường thật, còn Town 10 thì không.
2. **Hai scene tệ hơn (1094, 1100) đều quay ban đêm ở singapore-hollandvillage** (scene-1077 cùng khu nhưng trên đường lớn thì lại tốt hơn). Phần tăng nằm ở xe đỗ và xe dừng. OSM có đường nhưng không có làn đỗ xe hay lề, và độ rộng làn suy ra từ thẻ `lanes` (thường thiếu). Vì thế xe đỗ sát lề bị tính là off-road. scene-0061 cũng vậy: parked 0 → 100%, tức chiếc truck đỗ ở công trường nằm ngoài làn OSM.
3. **scene-0916 (bãi đỗ xe) không căn được.** Anchor chạm biên ±15 m và chỉ 15% quỹ đạo ego trên làn, vì bãi đỗ xe trong OSM là vùng (`amenity=parking`), không phải đường, nên Osm2Odr không sinh làn. scene-0655 cũng có bãi đỗ nhưng ego chủ yếu chạy trên đường nên vẫn ổn.
4. **Penetration không đổi ở cả 10 scene** (cùng số cặp mới: 4, 2, 0, 0, 0, 0, 4, 0, 1, 1). Lý do: metric hiện tại chỉ đo actor xuyên actor, và vị trí tương đối giữa các actor không phụ thuộc map (map chỉ đổi `z` qua `ground_snap`). Penetration giữa actor và nhà / vật tĩnh chưa đo được, vì map OSM không có nhà.
5. **Off-road vẫn còn cao (31–47%)**, chủ yếu do xe đỗ. Muốn giảm tiếp cần thêm làn `Parking` / `Shoulder` vào OpenDRIVE (từ thẻ `parking:lane` nếu có, hoặc nới làn ngoài cùng), hoặc đo off-road theo mặt đường nói chung thay vì chỉ làn Driving.

### So với tiêu chí pass của Phase 4

| Tiêu chí | Kết quả |
| --- | --- |
| `osm` giảm off-road so với `town` trên phần lớn scene | **Đạt**: 8/10 scene |
| `osm` giảm penetration | **Không đo được bằng metric hiện tại**: actor–actor không phụ thuộc map, còn actor–tĩnh cần map có nhà (mức C hoặc asset) |
| retention tăng khi bật proxy, QA không tụt | Chưa làm (proxy asset) |

## Chưa làm

- **Mức C:** gộp sweep LiDAR, bỏ vật động để có nền tĩnh, dùng đo Chamfer và lấy cao độ mặt đường (hiện map OSM phẳng ở z = 0 vì OSM không có cao độ).
- **Proxy asset** cho các category chưa có blueprint (Phase 4 bước 3).
- Đèn giao thông trên map OSM (đang tắt vì CARLA 1.0 crash).
- Làn đỗ xe / lề, xem nhận xét 5.
- Fallback cho cảnh bãi đỗ xe như scene-0916: cảnh báo khi điểm anchor thấp, hoặc quay về `town`.
- Penetration actor–tĩnh: cần map có vật tĩnh.

## Việc tiếp theo

1. Quyết định có nhận kết quả "đạt" của off-road không, và ghi lại rằng tiêu chí penetration cần đổi: đo actor–tĩnh, chờ mức C.
2. Mức C: nền LiDAR và Chamfer, sau đó dùng cao độ nền để đặt `z` map OSM.
3. Proxy asset.
