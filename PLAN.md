# Implementation plan N3-09A v2: TwinDrive, Real2Sim data engine cho dữ liệu 3D

> v2 thay cho v1 (commit `69b2bf5`). v1 chỉ phát lại cảnh và đổi thời tiết, chưa giải quyết pain point nào của khách hàng. v2 giữ lại phần kỹ thuật của v1 và bổ sung: bộ metrics chấm điểm dataset, dùng LiDAR/radar để dựng lại chính xác hơn, xử lý map và vật thể mà CARLA không có, và sinh tình huống nguy hiểm.

---

## 1. Pain point và khách hàng

**Khách hàng:** đội perception / ADAS / kiểm thử xe tự lái.

| Pain point | Hiện trạng | Data engine giải quyết thế nào |
| --- | --- | --- |
| Tình huống nguy hiểm hiếm và không thể quay thật (người lao ra từ sau xe rác, vật rơi giữa đường, cắt đầu xe) | Phải chờ hàng nghìn giờ chạy xe mới gặp; dàn dựng thật thì nguy hiểm | Lấy cảnh thật làm nền, **chèn tình huống nguy hiểm** vào, nhãn tự sinh |
| Gán nhãn 3D rất đắt | Một cảnh 20 s tốn nhiều giờ người gán | Một cảnh thật đã có nhãn → **N biến thể** (thời tiết × góc nhìn × tình huống), không cần gán lại |
| Model chưa được thử trong mưa, sương, đêm, chói | Dữ liệu thật thiếu cân bằng thời tiết | **Stress test:** cùng cảnh, đổi thời tiết, đo model tụt bao nhiêu |
| Đổi bộ sensor (vị trí camera, loại LiDAR) là dữ liệu cũ thành vô dụng | Phải thu và gán lại từ đầu | **Render lại cảnh cũ theo rig sensor mới** của khách |
| Không biết dữ liệu mô phỏng có đáng tin không | Dữ liệu sim thường bị nghi ngờ vì "không giống thật" | **Scorecard** đo độ trung thực, mức mất nhãn và độ hữu ích, theo từng cảnh và cả dataset |

Hàng cuối cùng là điểm khác biệt chính: không chỉ sinh thêm dữ liệu, mà **chứng minh bằng số** dữ liệu đó tốt đến đâu và mất gì so với dữ liệu thật.

## 2. Đầu ra

Với mỗi cảnh nuScenes đầu vào, pipeline xuất ra:

1. **Cảnh dựng lại** trong CARLA, kèm điểm trung thực (mục 3, nhóm A–B).
2. **N biến thể có nhãn:** thời tiết × góc nhìn / rig sensor × tình huống nguy hiểm. Mỗi biến thể có camera, LiDAR, radar và nhãn 3D/2D.
3. **Scorecard của dataset:** đủ 5 nhóm metric ở mục 3, có so sánh baseline với pilot.

---

## 3. Bộ metrics chấm điểm dataset (trọng tâm)

Một dataset sinh ra chỉ có giá trị khi trả lời được 4 câu hỏi: **dựng lại có đúng không, có mất nhãn không, có đa dạng không, có dùng được để huấn luyện / kiểm thử model không.** Mỗi metric dưới đây đều đo tự động, trừ nhóm D có thêm phần người kiểm tra.

### A. Độ trung thực hình học (vật thể đặt có đúng chỗ không)

| Metric | Cách đo | Ý nghĩa |
| --- | --- | --- |
| Center error, yaw error (median / p95) | So transform đọc lại từ CARLA với GT nuScenes tại keyframe (`from_carla`) | Converter và replay không có bug |
| BEV IoU, 3D IoU | Box của blueprint CARLA so với box GT | Mức lệch kích thước do dùng mẫu xe gần đúng |
| Sai số vận tốc | Vận tốc của track dựng lại so với **vận tốc Doppler của radar** trên cùng vật | Chuyển động giữa các keyframe 2 Hz có đúng không |
| Ground contact error | Đáy box so với mặt đường CARLA tại cùng `(x, y)` | Vật lơ lửng hoặc lún |
| Penetration rate | % cặp vật xuyên nhau, % vật xuyên nhà / tường | Lỗi map hoặc lỗi kích thước |
| Off-road rate | % quỹ đạo ego và xe khác nằm ngoài mặt đường CARLA | Map CARLA khớp đường thật đến đâu |

### B. Độ trung thực cảm biến (CARLA "nhìn thấy" cảnh giống xe thật không)

| Metric | Cách đo | Ý nghĩa |
| --- | --- | --- |
| LiDAR point ratio theo vật | Số điểm LiDAR CARLA rơi vào box ÷ `num_lidar_pts` của annotation nuScenes. Báo median \|log ratio\| | Vật có cùng độ "nhìn thấy được" với LiDAR không |
| Radar hit ratio theo vật | Số điểm radar CARLA trong box ÷ `num_radar_pts` | Như trên, cho radar |
| Radar velocity error | Vận tốc hướng tâm từ radar CARLA so với radar thật trên cùng vật | Chuyển động có khớp ở mức cảm biến không |
| Chamfer distance nền | Point cloud tĩnh CARLA so với point cloud thật (đã bỏ vật động) | Môi trường tĩnh giống thật đến đâu; chỉ có nghĩa với map mức B trở lên |
| 2D IoU | 2D box từ mask CARLA so với box GT chiếu lên ảnh | Camera đặt đúng không |
| FID / KID ảnh | Ảnh CARLA so với ảnh thật cùng camera, chia theo thời tiết | Khoảng cách hình thức sim-real (domain gap) |

`num_lidar_pts` và `num_radar_pts` có sẵn trong mỗi `sample_annotation` của nuScenes, nên nhóm B đo được mà không phải gán thêm.

### C. Mất nhãn và chất lượng nhãn

| Metric | Cách đo |
| --- | --- |
| **Object retention rate** | Số vật giữ được ÷ số vật trong GT, chia theo category và theo lý do bị bỏ (không có blueprint, spawn lỗi, bị lọc) |
| **Category fidelity** | % vật được dựng bằng đúng loại / gần đúng (proxy) / bị bỏ (xem mục 5) |
| Label survival theo biến thể | Số nhãn sau lọc ÷ trước lọc, theo thời tiết và góc camera |
| Ghost rate | % nhãn không có pixel hoặc điểm LiDAR nào (nhãn ma) |
| Miss rate | % vật có pixel trong instance mask mà không có nhãn |
| Attribute preservation | Thuộc tính nuScenes (đỗ / đang chạy, visibility) có giữ đúng không |
| QA pass rate, độ đồng thuận | Người kiểm tra lấy mẫu 5–10% frame, người thứ hai review 20% để tính đồng thuận |

### D. Độ đa dạng và độ phủ

- Số biến thể có nhãn mỗi cảnh, số frame có nhãn mỗi cảnh.
- Lưới phủ thời tiết × thời điểm × góc nhìn: ô nào đã có dữ liệu.
- Histogram category so với nuScenes gốc, để phát hiện bị lệch.
- Số tình huống nguy hiểm sinh được, phân bố TTC (time-to-collision) và khoảng cách nhỏ nhất.

### E. Độ hữu ích (thước đo cuối cùng cho khách hàng)

| Metric | Cách đo | Ý nghĩa |
| --- | --- | --- |
| **Detector consistency (sim-real gap)** | Chạy cùng một model 3D đã huấn luyện sẵn trên nuScenes (ví dụ CenterPoint cho LiDAR, BEVFusion / FCOS3D cho camera, trong mmdetection3d) trên frame thật và trên bản dựng lại. Gap = mAP_thật − mAP_sim | Gap nhỏ ⇒ bản dựng lại đủ trung thực để thay cảnh thật khi kiểm thử |
| **Robustness curve** | mAP của model trên các biến thể mưa / sương / đêm so với trời quang của cùng cảnh | Đây là **báo cáo stress test** giao cho khách |
| Hazard detection | Model có phát hiện vật nguy hiểm được chèn vào không, phát hiện ở TTC bao nhiêu | Kiểm thử tình huống nguy hiểm |
| Training gain (mở rộng) | Huấn luyện thêm bằng dữ liệu sim, đo mAP trên tập val thật | Dữ liệu sinh ra có giúp model tốt hơn không |

**Không gộp thành một điểm duy nhất.** Mỗi nhóm có ngưỡng đạt riêng, đặt sau khi đo baseline trên 2–3 cảnh. Không điền số ước đoán.

---

## 4. Map cảnh thật sang CARLA (phần khó nhất)

Có 4 mức, làm theo thứ tự từ rẻ đến đắt. Metric nhóm A–B (off-road, penetration, Chamfer) cho biết mức nào đủ dùng.

| Mức | Cách làm | Ưu | Nhược |
| --- | --- | --- | --- |
| **A. Town có sẵn** | Chọn anchor trên Town CARLA sao cho quỹ đạo ít đâm nhà nhất (đã có trong v1) | Rẻ, chạy ngay | Đường, nhà khác thật hoàn toàn |
| **B. Đường thật từ OpenStreetMap** | Lấy OSM của khu vực cảnh (Boston Seaport, Singapore one-north / Queenstown / Holland Village) → `carla.Osm2Odr.convert()` → `client.generate_opendrive_world()`. Căn chỉnh bằng tọa độ gốc của map nuScenes (`REFERENCE_COORDINATES` trong `nuscenes/scripts/export_poses.py`), rồi tinh chỉnh bằng cách khớp quỹ đạo ego với làn đường | Hình học đường khớp thật, không cần sửa Unreal | Chỉ có mặt đường, không có nhà / cây; OSM có thể lệch vài mét |
| **C. Thêm nền tĩnh từ LiDAR** | Gộp các lần quét LiDAR của cả cảnh, bỏ điểm trong box vật động → point cloud nền → mesh. Dùng ngay để đo Chamfer và ground height; import vào CARLA cần bản build từ source + Unreal Editor | Có nhà, vỉa hè, cột đúng vị trí thật | Nặng; mesh thô |
| **D. Dựng lại bằng neural rendering** | 3D Gaussian Splatting / NVIDIA NuRec, Cosmos Transfer | Ảnh gần như thật | Cần CUDA 12.8+, Ubuntu 22.04, GPU mạnh; lệch khỏi trọng tâm CARLA |

**Đề xuất:** MVP dùng mức A + B. Mức C chỉ dùng cho metric (Chamfer, cao độ mặt đường cho `ground_snap`), chưa import vào CARLA. Mức D để mở rộng.

## 5. Vật thể CARLA không có (xe rác, xe kéo, xe công trình, vật rơi, con vật…)

Thay vì bỏ hết như Phase 1 hiện tại, dùng 5 bậc, ưu tiên từ trên xuống. Bậc được dùng được ghi vào nhãn của từng vật để metric *category fidelity* đo được.

| Bậc | Cách làm | Ví dụ |
| --- | --- | --- |
| 1. Đúng loại | Blueprint cùng loại, kích thước gần nhất (`match_size`) | car → sedan có kích thước gần nhất |
| 2. Gần loại | Blueprint cùng nhóm lớn | ambulance → van |
| 3. **Proxy ghép** | Ghép xe có sẵn với static prop của CARLA cho đúng hình khối. **Nhãn 3D vẫn lấy từ GT nuScenes**, chỉ ngoại hình là gần đúng | xe kéo = đầu kéo + container prop; vật rơi = prop thùng / hộp; công trình = cọc + rào |
| 4. **Asset mới** | Import model 3D (nguồn license CC, hoặc sinh bằng image-to-3D) vào CARLA. Cần CARLA build từ source + Unreal Editor | xe rác, xe công trình |
| 5. Bỏ | Không có cách nào ở trên; ghi lý do | — |

CARLA không cho phép phóng to / thu nhỏ actor qua Python API, nên bậc 3 phải ghép từ các mẫu có sẵn chứ không kéo giãn được.

**Đề xuất:** MVP làm bậc 1–3. Bậc 4 chỉ làm 1–2 loại có giá trị cao nhất cho kịch bản nguy hiểm (ví dụ xe rác / xe tải lớn đỗ che tầm nhìn), sau khi có máy build CARLA từ source.

## 6. Tình huống nguy hiểm

Lấy cảnh thật làm nền, chèn tình huống theo template. Biết trước quỹ đạo ego (từ `ego_pose`) nên đặt được nguy hiểm đúng đường xe sẽ đi, và nhãn sinh tự động.

| Template | Mô tả | Tham số quét |
| --- | --- | --- |
| Vật cản tĩnh trong làn | Vật rơi, xe hỏng, cọc công trình trên quỹ đạo ego | Loại vật, khoảng cách, thời tiết |
| Người lao ra từ chỗ khuất | Người đi bộ bước ra từ sau xe lớn đỗ bên đường (xe rác / xe tải, bậc 3–4 ở mục 5) | TTC 1–3 s, tốc độ người |
| Cắt đầu xe | Lấy một xe có thật trong cảnh, dời quỹ đạo sang làn ego sớm hơn | Khoảng cách cắt, tốc độ |

Metrics: TTC nhỏ nhất, khoảng cách nhỏ nhất, vật nguy hiểm xuất hiện ở những camera / LiDAR / radar nào, model có phát hiện kịp không (nhóm E).

**Giới hạn:** ego phát lại theo quỹ đạo thật (open-loop), không phản ứng với nguy hiểm. Đủ cho kiểm thử **perception**. Kiểm thử **planning** cần closed-loop (ego tự lái), nằm ngoài phạm vi.

---

## 7. Cờ baseline vs pilot (`config.yaml`)

Baseline và pilot chạy cùng code, chỉ khác cờ. Phase cuối so sánh hai bên bằng scorecard.

| Cờ | Phase | Baseline | Pilot |
| --- | --- | --- | --- |
| `match_size` | 1 | blueprint mặc định theo nhóm | blueprint có kích thước gần nhất |
| `asset_mode` | 1, 4 | `drop`: bỏ vật không có blueprint | `proxy`: bậc 1–3 ở mục 5 |
| `interpolate` | 2 | chỉ đặt tại keyframe | lerp + SLERP giữa keyframe |
| `refine_traj` | 2 | nội suy giữa keyframe 2 Hz | tinh chỉnh bằng LiDAR sweep 20 Hz + vận tốc radar (đã thử ở `refine.py`: kém hơn lerp, không dùng) |
| `ground_snap` | 2 | giữ `z` phẳng theo `ego_pose` | ghim `z` theo mặt đường CARLA |
| `map_mode` | 4 | `town`: mức A | `osm`: mức B |
| `occlusion_filter` | 5 | chỉ lọc theo khung ảnh | lọc visibility bằng lưới điểm + depth / instance mask |

---

## 8. Các phase

Mỗi phase chỉ được sang phase sau khi qua kiểm tra của chính nó.

**Cấu trúc repo:**

```
src/
├─ config.yaml        # cờ baseline/pilot, seed, đường dẫn
├─ convert.py         # Phase 1 ✅
├─ dump_blueprints.py # Phase 1 ✅ (chưa chạy trên CARLA)
├─ replay.py          # Phase 2
├─ rig.py             # Phase 3
├─ worldgen.py        # Phase 4: OSM → OpenDRIVE, proxy asset
├─ variants.yaml      # Phase 5
├─ hazards.py         # Phase 5
├─ export.py          # Phase 5
├─ evaluate.py        # scorecard, dùng ở Phase 2–6
├─ tests/
└─ docs/label_spec.md # annotator
```

### Phase 0: Setup ✅

Xong trên Runpod (RTX 3090, xem [SET_UP.md](SET_UP.md)). `python smoke_test.py --out out/smoke`: 13/13 check pass (server ~138 tick/s, LiDAR ~14k điểm/frame, radar ~110 điểm, semantic 15 lớp). `blueprints.json` đã sinh. Trên server không màn hình, CARLA phải chạy bằng user khác root với `-RenderOffScreen` và `VK_ICD_FILENAMES` trỏ sang ICD EGL của NVIDIA.

- **Input:** máy có GPU rời (kiểm tra `nvidia-smi`), CARLA 0.9.16, nuScenes v1.0-mini (có cả LiDAR và radar), tài khoản nuscenes.org.
- **Logic:**
  1. Chạy server CARLA: `./CarlaUE4.sh -quality-level=Low`.
  2. `pip install carla==0.9.16 nuscenes-devkit pyquaternion numpy opencv-python` (Python 3.10–3.12).
  3. Load `NuScenes(version='v1.0-mini', dataroot=...)`.
  4. Spawn 1 xe + camera RGB + LiDAR + radar, lưu 1 frame mỗi loại.
  5. Chạy `dump_blueprints.py` → `blueprints.json`.
- **Pass khi:** cả hai smoke test chạy được.
- **Rủi ro:** thiếu GPU / VRAM. Báo sớm để chuyển máy.

### Phase 1: Converter ✅

Xong, xem [PHASE_1.md](PHASE_1.md). Hệ ego0 → CARLA (lật `y`, đổi chiều yaw, trừ `R·bbox.location`), Euler theo quy ước CARLA (không dùng scipy), chọn blueprint theo `match_size`, danh sách vật bị bỏ. 10/10 unit test pass.
**Còn phải sửa:** thêm `asset_mode=proxy` (bậc 2–3 ở mục 5) thay cho việc bỏ hết category không có blueprint.

### Phase 2: Replay + tinh chỉnh quỹ đạo bằng LiDAR / radar

**Trạng thái (MVP):** `replay.py` chạy được trên scene-0061 (19 s, 223 vật thể, video H.264). Đã có: chọn anchor theo spawn point giữ quỹ đạo ego trên làn nhiều nhất, synchronous 0.05 s, lerp + SLERP (`--no-interpolate` cho baseline), actor pool, sai số `from_carla` tại keyframe (= 0), khoảng hở đáy box – mặt đất, % xe ra khỏi làn. **Phát hiện:** (1) hệ `ego0` phải bỏ pitch/roll của ego đầu tiên (`level()`), nếu không cả cảnh nghiêng theo (scene-0061: 0.6°); (2) nuScenes giữ `z` ego = 0 nhưng box có cao độ thật của đường dốc, nên ~50% vật lơ lửng > 0.3 m trên map CARLA phẳng → `ground_snap` (mặc định, `--no-ground-snap` cho baseline): bắn tia từ đáy box + 2 m xuống mặt đất CARLA tại mỗi keyframe, dịch `z`, nội suy giữa keyframe. scene-0061: vật lơ lửng/lún > 0.3 m từ 41–89% xuống 0%, |dz| trung vị 0.23–0.43 m; 21 vật (chủ yếu người đi bộ) bị dịch > 0.8 m, sâu nhất −1.86 m: trong cảnh thật họ có thể đứng trên cầu/bậc thang mà CARLA không có, nên bị kéo xuống mặt đường. (3) `refine_traj` đã thử (`refine.py`) và **không dùng**: căn tâm điểm LiDAR trừ bias góc nhìn, lặp kiểu ICP, fit một parabol (gia tốc đều) mỗi khoảng, bỏ khoảng vật đứng yên. Kiểm tra bằng cách giấu mỗi keyframe thứ hai (khoảng 1 s) trên 10 scene mini: lerp đã sai trung bình chỉ 4–12 cm với vật đang chạy (người 0.038 m, xe 0.121 m), còn refine làm tăng lên (0.059 / 0.138 m, 15% box tệ hơn, 2–13% tốt hơn); radar cũng không thấy vận tốc tốt hơn. Nhiễu tâm điểm LiDAR (tập điểm nhìn thấy đổi theo từng sweep) lớn hơn sai số lerp; với khoảng thật 0.5 s sai số lerp còn nhỏ hơn (tỉ lệ ~T²). Giữ lerp + SLERP. (4) **BEV IoU** (box actor = kích thước blueprint, so với nhãn) và **penetration** (cặp box replay chồng nhau cả BEV lẫn chiều cao, trừ các cặp vốn chồng trong nhãn như người + xe đạp) tại mọi keyframe. scene-0061 pilot: IoU trung vị xe 0.94, moto 0.96, xe đạp 0.92, bus 0.83, truck 0.83, cone 0.79, ego 0.91; **người đi bộ 0.22 và barrier 0.33**: vì walker CARLA chỉ 0.38–0.5 m vuông còn box nuScenes 0.67×0.74 m (tính cả biên độ tay), và chỉ có 1 barrier 1.21×0.38 m so với nhãn 2.07×0.64 m. Sai số vị trí tại keyframe = 0, nên IoU < 1 hoàn toàn do kích thước asset (cần `asset_mode=proxy`). Penetration mới: pilot 0, baseline (`--no-match-size`) 39 box / 5 cặp (cone + cone, xe đạp + xe đạp). (5) **Anchor theo quỹ đạo vật thể** (`--anchor-mode objects`, mặc định; `ego` = baseline spawn point): raster làn Driving của map thành lưới 0.5 m, thử mọi waypoint cách 1 m theo hướng làn, điểm = ½ tỉ lệ quỹ đạo ego trên làn + ½ tỉ lệ keyframe xe trên làn; điểm cuối đo lại bằng `get_waypoint`. 10 scene mini trên Town10HD: keyframe xe trên làn trung bình 35% → 59%, quỹ đạo ego 84% → 92% (2 scene ego giảm vì đổi cho xe: 0655 100 → 92%, 0796 82 → 75%). scene-0061: car off-road 47 → 21%, xe đạp 100 → 9%, moto 59 → 0%, truck/bus vẫn 77/100% (xe đỗ hoặc làn thật không có trong Town10). Phần còn lại cần map giống đường thật (`map_mode=osm`, Phase 4). **Chưa làm:** nghiêng xe theo dốc đường, thử map khác ngoài Town10 (đổi map ảnh hưởng server dùng chung).

- **Input:** output Phase 1, chuỗi `ego_pose`, LiDAR sweep 20 Hz và radar 13 Hz của scene, anchor (mức A).
- **Logic:**
  1. **Chọn anchor:** chiếu quỹ đạo ego (đệm ±15 m) lên map bằng `carla_map.get_waypoint(...)`, chọn anchor ít đâm nhà / rơi khỏi map nhất (ưu tiên `Town10HD`, `Town03`, `Town05`).
  2. Synchronous mode, `fixed_delta_seconds = 0.05`.
  3. **Nội suy** giữa keyframe: lerp vị trí, SLERP quaternion, không extrapolate (cờ `interpolate`).
  4. **Tinh chỉnh** (cờ `refine_traj`): annotation chỉ có ở keyframe 2 Hz. Giữa hai keyframe, lấy điểm LiDAR sweep trong box nội suy (nới rộng một chút), khớp box vào điểm (ICP hoặc căn tâm điểm) để sửa vị trí. Dùng vận tốc radar (`vx_comp`, `vy_comp`) của các điểm trong box để kiểm tra vận tốc track. Giữ cập nhật mượt, có giới hạn bước sửa để tránh nhảy.
  5. **Spawn:** `spawn_actor` ở vị trí tạm (`z + 50`), rồi ngay `set_simulate_physics(False)` và `set_transform(target)`, để tránh `try_spawn_actor` trả `None` khi xe đỗ sát nhau. Giữ actor pool suốt vòng đời instance, mỗi tick chỉ `set_transform`. Áp `ground_snap` nếu bật.
  6. Tại tick trùng keyframe: đọc lại transform, `from_carla` về frame nuScenes, so với GT.
- **Output:** video 20 s, `replay_errors.csv`, metric nhóm A (center, yaw, BEV IoU, vận tốc, ground contact, penetration, off-road).
- **Pass khi:** xe chạy mượt đúng quỹ đạo, sai số nhỏ; `refine_traj` không làm sai số tại keyframe tăng lên (và không làm sai số tại keyframe bị giấu tăng lên; đây là điều kiện nó trượt).
- **Lưu ý:** sai số tại keyframe chỉ chứng minh converter không có bug, chưa chứng minh cảnh giống thật; nhóm B và E mới trả lời câu đó.

### Phase 3: Rig cảm biến (camera + LiDAR + radar)

**Trạng thái:** `rig.py` + `replay.py --rig nuscenes` (hoặc `--rig rig.json` của khách) chạy được trên scene-0061 (194 s, 39 keyframe, 319 MB). Sensor bay theo hệ ego, không spawn actor ego (thân xe sẽ lọt vào ảnh và LiDAR). Mỗi keyframe lưu 6 camera (RGB, instance, depth cm), LiDAR và 5 radar trong hệ ego nuScenes, `actors.json` (actor id ↔ `instance_token`). Timeline tick = đúng các sweep LiDAR thật (20 Hz, chứa keyframe), để bước thời gian sim khớp thật. **Kiểm chứng:** test 6 camera (chiếu CARLA = chiếu nuScenes khi principal point ở giữa, lệch < 1e-6 px; `get_matrix()` lệch < 6e-8); test cột mốc PASS (xe 10 m trên trục quang: tâm mask lệch ≤ 5 px). **Metric nhóm B (scene-0061):** 2D IoU mask so với box actor chiếu bằng intrinsic CARLA 0.74 (mask ≥ 2000 px: 0.83) → pose và calibration đúng; so với box GT 0.13 (0.37), đặt principal point về giữa 0.30 (0.43): phần còn lại do `ground_snap` dịch z, hình xe khác box, che khuất. LiDAR point ratio trung vị 1.0 (|log| 0.61; bus 0.25 vì chỉ có 1 mẫu bus ngắn hơn); phải dùng 1.39 M điểm/s (vì CARLA mặc định bỏ ngẫu nhiên 45% điểm, xem PHASE_3.md), 700k chỉ được ~0.5. Radar hit ratio 0.67. Vận tốc radar: vật đứng yên lệch 0.11 m/s, vật chạy **2.5 m/s** vì CARLA báo vận tốc 0 cho actor dịch bằng transform → file radar có thêm cột `v_track` (vận tốc hướng tâm từ quỹ đạo, lệch 0.16 m/s). **Lưu ý:** actor mới spawn chỉ render bánh xe ở 2 frame đầu → tick khởi động 3 lần; sensor phải đứng ở pose đầu trước tick đầu (radar tự tính vận tốc từ vị trí tick trước). **Chưa làm:** FID/KID (39 ảnh mỗi camera quá ít, để Phase 6), Chamfer (cần map mức B), radar 2 chế độ gần/xa, ngưỡng pass cho point ratio và 2D IoU (đo thêm 2–3 scene).

- **Input:** `calibrated_sensor` của 6 camera, LiDAR, 5 radar; actor ego; output Phase 2.
- **Logic:**
  1. **Camera:** FOV ngang `2·atan(W/(2·fx))`, ảnh 1600×900. Pose: `R_carla = S @ R_cam @ B`, với `B = [[0,1,0],[0,0,-1],[1,0,0]]`, `S = diag(1,−1,1)`.
  2. Rút `(pitch, yaw, roll)` bằng `convert.carla_euler`. Unit test bắt buộc cho **cả 6 camera**: so `carla.Transform(...).get_matrix()[:3, :3]` với `R_carla`.
  3. Test cột mốc: đặt vật ở điểm biết trước, so pixel thực tế với pixel tính từ intrinsic.
  4. **LiDAR:** cấu hình gần HDL-32E của nuScenes (32 kênh, 20 Hz, tầm khoảng 70 m, FOV dọc khoảng +10° / −30°). **Radar:** 5 `sensor.other.radar` đặt đúng pose, FOV và tầm theo ARS 408.
  5. Gắn RGB + instance + depth cho mỗi camera.
  6. 2D IoU, hai phép so tách bạch:
     - Chiếu 3D box actor CARLA bằng intrinsic CARLA (`cx = W/2, cy = H/2`) so với mask CARLA → kiểm chứng pose và calibration.
     - So với 2D box GT chiếu bằng devkit. CARLA luôn đặt principal point giữa ảnh còn nuScenes lệch vài đến vài chục pixel; phần lệch này ghi vào phân tích, không chỉnh code cho khớp.
  7. **Rig của khách:** rig đọc từ file cấu hình, nên đổi sang bộ sensor khác chỉ cần thay file.
- **Output:** dữ liệu 3 loại cảm biến mỗi frame; metric nhóm B (point ratio, radar hit ratio, radar velocity error, 2D IoU, FID / KID).
- **Pass khi:** test 6 camera và cột mốc đạt; point ratio và 2D IoU có ngưỡng đặt sau khi đo 2–3 scene.

### Phase 4: Map thật và vật thiếu

- **Input:** scene đã chạy được ở Phase 2–3, OSM khu vực, catalog static prop CARLA.
- **Logic:**
  1. **Mức B:** OSM → `Osm2Odr` → `generate_opendrive_world`. Căn chỉnh bằng `REFERENCE_COORDINATES` của nuScenes, tinh chỉnh bằng khớp quỹ đạo ego với làn.
  2. **Nền LiDAR (mức C, chỉ để đo):** gộp sweep, bỏ vật động → point cloud nền; dùng để đo Chamfer và lấy cao độ mặt đường.
  3. **Proxy asset (bậc 2–3):** bảng category → công thức ghép (xe có sẵn + prop), có offset để khớp box GT.
- **Output:** cùng scene chạy ở `map_mode=town` và `osm`; metric off-road, penetration, Chamfer so sánh 2 mức; category fidelity trước và sau proxy.
- **Pass khi:** `osm` giảm off-road và penetration so với `town` trên phần lớn scene thử; retention tăng khi bật proxy mà QA không tụt.

### Phase 5: Biến thể, tình huống nguy hiểm, nhãn

- **Input:** pipeline Phase 2–4, `variants.yaml` (thời tiết, offset camera / rig, template nguy hiểm, seed), label spec.
- **Logic:**
  1. **Thời tiết:** `WeatherParameters` (preset hoặc tự chỉnh), gồm mưa, sương, đêm, chói nắng.
  2. **Góc nhìn / rig:** yaw ±10–15°, pitch, độ cao, FOV, hoặc rig của khách.
  3. **Tình huống nguy hiểm:** chèn theo template ở mục 6, tính TTC và khoảng cách nhỏ nhất.
  4. **Tách lượt render để tiết kiệm VRAM:** mỗi góc camera / rig chạy depth + instance + LiDAR + radar **một lần**; các biến thể thời tiết cùng góc chỉ render RGB và dùng lại nhãn.
  5. **Nhãn mỗi frame:** `instance_token`, category, bậc asset (mục 5), 3D box, 2D box, mask RLE, visibility (lưới điểm + depth), số điểm LiDAR / radar trong box, cờ "vật nguy hiểm được chèn".
  6. **Lọc tự động:** mask rỗng, box ngoài khung, vật quá nhỏ; nếu bật `occlusion_filter` thì lọc thêm theo visibility.
- **Output:** `scene_xxx/variant_yy/{camera, lidar, radar, labels.json}`, `manifest.json` (số biến thể, số nhãn trước và sau lọc, lý do loại); metric nhóm C và D.

### Phase 6: Scorecard, độ hữu ích, QA

- **Input:** output Phase 5 của 5–10 scene (cả Boston lẫn Singapore), config baseline và pilot, model 3D huấn luyện sẵn trên nuScenes.
- **Logic:**
  1. Chạy cả hai config trên cùng scene.
  2. **Nhóm E:** chạy model trên frame thật và bản dựng lại → detector consistency; chạy trên các biến thể thời tiết → robustness curve; trên cảnh có nguy hiểm → hazard detection.
  3. **QA:** lấy mẫu 5–10% frame, phân tầng theo thời tiết / camera / template nguy hiểm. Review theo checklist (box lệch, thiếu vật, sai class, lơ lửng, xuyên nhau, proxy trông vô lý). Người thứ hai review 20% mẫu.
  4. `evaluate.py` gom toàn bộ metric thành scorecard.
- **Output:** scorecard baseline vs pilot, báo cáo stress test, báo cáo QA, mục giới hạn, video minh họa.

| Nhóm | Metric chính | Baseline | Pilot |
| --- | --- | --- | --- |
| A | Center / yaw error, BEV IoU, velocity error, off-road %, penetration % | đo | đo |
| B | LiDAR point ratio, radar hit ratio, 2D IoU, FID | đo | đo |
| C | Retention, category fidelity, ghost / miss rate, QA pass rate | đo | đo |
| D | Biến thể / cảnh, frame có nhãn / cảnh, số tình huống nguy hiểm | 1 | đo |
| E | Detector gap sim-real, robustness curve, hazard detection | đo | đo |

Các ô "đo" phải lấy từ lần chạy thật, không điền số ước đoán.

**Mục giới hạn nên có:** domain gap ảnh, map CARLA chỉ có mặt đường (mức B), proxy asset trông khác vật thật, pedestrian không có animation tự nhiên, ego open-loop, license nuScenes (phi thương mại: dữ liệu sinh ra từ nuScenes cũng chịu điều khoản này khi giao cho khách).

---

## 9. MVP và mở rộng

| | MVP (phải có) | Mở rộng (nếu còn thời gian) |
| --- | --- | --- |
| Map | Mức A + B | Mức C import vào CARLA, mức D |
| Vật thiếu | Bậc 1–3 (proxy) | Bậc 4: 1–2 asset mới |
| Dựng lại | Nội suy + tinh chỉnh LiDAR / radar | — |
| Cảm biến | Camera + LiDAR + radar | Rig của khách hàng cụ thể |
| Nguy hiểm | 2 template: vật cản tĩnh, người lao ra | Cắt đầu xe; closed-loop |
| Metrics | Nhóm A–D đầy đủ, E: detector gap + robustness | E: training gain |

## 10. Label spec (`docs/label_spec.md`): chốt trước Phase 5

Annotator viết trong lúc engineer làm Phase 2–3:

1. **Ngưỡng "lơ lửng / xuyên nhau" chấp nhận được:** blueprint chỉ gần đúng `size` nuScenes nên xe đỗ sát có thể chạm vỏ vài cm. Lệch dài / rộng do khác model không tính lỗi nếu tâm đáy khớp.
2. **Ngưỡng visibility giữ nhãn:** ví dụ `< 10%` điểm lưới nhìn thấy hoặc mask `< 100 px` thì loại; ghi lý do vào `manifest.json`.
3. **Tiêu chí proxy chấp nhận được:** hình khối và kích thước khớp box GT; khi nào proxy bị coi là lỗi QA.
4. **Tiêu chí tình huống nguy hiểm hợp lệ:** vật chèn không xuyên vật khác, đứng trên mặt đường, TTC nằm trong khoảng template.
5. **Giải mã sensor CARLA 0.9.16:**
   - Depth (m): `1000 * (R + G*256 + B*65536) / (256**3 − 1)`, raw buffer thứ tự BGRA.
   - Instance segmentation: kênh R là semantic tag, `(G, B)` mã hóa ID actor; map sang `instance_token` qua bảng `actor.id ↔ instance_token` lưu lúc spawn.

## 11. Chia việc

| Người | Việc |
| --- | --- |
| AI engineer | Phase 0–5, `evaluate.py`, nhóm E |
| Data annotator | `label_spec.md`, checklist QA, review ở Phase 6, chọn danh sách category thiếu và đề xuất công thức proxy |

## 12. Rủi ro chính

| Rủi ro | Hậu quả | Cách giảm |
| --- | --- | --- |
| Không có GPU đủ mạnh | Không chạy được Phase 0, 2–6 | Báo mentor sớm; dùng `-quality-level=Low`, tách lượt render |
| OSM lệch so với nuScenes | Mức B không tốt hơn mức A | Khớp quỹ đạo ego với làn; metric off-road cho biết ngay |
| Import asset mới cần build CARLA từ source | Bậc 4 rất tốn thời gian | Để ngoài MVP, dùng proxy |
| Model 3D huấn luyện sẵn không chạy được trên dữ liệu CARLA (khác intensity LiDAR, khác ảnh) | Nhóm E khó diễn giải | Báo cáo gap theo từng cảm biến; đây chính là thông tin khách cần |
| Phạm vi quá rộng | Không xong MVP | Làm đúng thứ tự phase; mở rộng chỉ khi MVP xong |
