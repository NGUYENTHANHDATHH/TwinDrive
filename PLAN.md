# Implementation plan N3-09A v2: TwinDrive, Real2Sim data engine cho dữ liệu 3D

> v2 thay cho v1 (commit `69b2bf5`). v1 chỉ phát lại cảnh và đổi thời tiết, chưa giải quyết pain point nào của khách hàng. v2 giữ lại phần kỹ thuật của v1 và bổ sung: bộ metrics chấm điểm dataset, dùng LiDAR/radar để dựng lại chính xác hơn, xử lý map và vật thể mà CARLA không có, và sinh tình huống nguy hiểm.

Tài liệu gồm hai phần:

- [Phần 1: Kế hoạch](#phần-1-kế-hoạch): pain point, bộ metric, các phase.
- [Phần 2: Vấn đề còn tồn tại](#phần-2-vấn-đề-còn-tồn-tại-và-cách-người-khác-đã-giải-quyết): giới hạn sau Phase 5, cách xử lý và kết quả đã thử.

---

# Phần 1: Kế hoạch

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

Xong trên Runpod (RTX 3090). `python smoke_test.py --out out/smoke`: 13/13 check pass (server ~138 tick/s, LiDAR ~14k điểm/frame, radar ~110 điểm, semantic 15 lớp). `blueprints.json` đã sinh. Trên server không màn hình, CARLA phải chạy bằng user khác root với `-RenderOffScreen` và `VK_ICD_FILENAMES` trỏ sang ICD EGL của NVIDIA.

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

---

# Phần 2: Vấn đề còn tồn tại và cách người khác đã giải quyết

Cập nhật 2026-12-10. Hạn nộp: 14/12.

Phần này tổng hợp các vấn đề còn tồn tại của TwinDrive sau Phase 5, cùng cách các bài báo, tài liệu và diễn đàn đã xử lý những vấn đề tương tự.

Vấn đề được xếp theo mức độ ảnh hưởng:
- **Mức 1:** làm sai hoặc yếu kết luận của báo cáo.
- **Mức 2:** làm giảm chất lượng dữ liệu, có cách sửa rẻ.
- **Mức 3:** giới hạn đã biết, chỉ cần ghi vào báo cáo.
- **Mức 0:** cách đang làm đã khớp với cách người khác làm.

Quy ước: chỗ nào có ghi **chưa có nguồn** là suy luận của nhóm và cần tự kiểm tra trên pod. Các nguồn mới chỉ đọc qua phần tóm tắt, chưa đọc toàn văn.

---

## Mức 1: ảnh hưởng tới kết luận

### 1.1 Các pass thời tiết chỉ đổi ảnh RGB, nhưng detector dùng LiDAR
- **Hiện trạng:**
  - Các pass `rain`, `fog`, `night` và `glare` chỉ render lại camera.
  - PointPillars chỉ đọc LiDAR, nên không thấy thời tiết.
  - Vì vậy đường cong "robustness theo thời tiết" đo bằng detector hiện tại sẽ phẳng.
  - Nhóm cho rằng LiDAR raycast của CARLA không chịu ảnh hưởng của thời tiết, nhưng **chưa có nguồn** xác nhận.
- **Người khác làm gì:**
  - **Robo3D (ICCV 2023)** mô phỏng nhiễu trên nuScenes: fog, snow, wet ground, beam missing, crosstalk, incomplete echo, motion blur. Mỗi loại có 3 mức độ, có code, và chấm robustness bằng mCE/mRR ([paper](https://arxiv.org/pdf/2303.17597), [ICCV](https://openaccess.thecvf.com/content/ICCV2023/papers/Kong_Robo3D_Towards_Robust_and_Reliable_3D_Perception_against_Corruptions_ICCV_2023_paper.pdf), [code](https://www.github.com/ldkong1205/Robo3D)).
  - **Dong et al. (CVPR 2023)** dùng 27 loại nhiễu cho 3D detection, gồm snow, rain, fog và strong sunlight. Họ kết luận rằng data augmentation chỉ giúp robustness rất ít.
  - **MultiCorrupt** có 10 loại nhiễu, tác động lên LiDAR, lên camera, hoặc lên cả hai.
- **Hướng xử lý (cần chọn một):**
  - **(a)** Dùng fog/snow LiDAR của Robo3D làm "thời tiết" cho nhánh LiDAR. Chạy offline trên `LIDAR_TOP.npy` sẵn có, không cần CARLA.
  - **(b)** Thêm một detector camera để các pass RGB có ý nghĩa.
  - Với hạn 14/12, nên làm **(a)**.
- **Kết quả thử (a), 2026-12-10:**
  - **Phạm vi:** đủ 10 scene mini, pass `nuscenes-none-clear`, 404 keyframe. Chạy `detect.py --corrupt` ([robo3d_c.py](robo3d_c.py)). Bảng mAP lưu ở `out/p5v2/detector_map_<nhiễu>_<mức>.md` trên pod. Bản 2 scene chạy trước đó nằm ở `out/p5v2/robo3d_2scenes/`.
  - **Cách đọc bảng:** "giữ lại" = mAP khi có nhiễu / mAP sạch. mAP sạch của real là 0.409, của sim là 0.265.

  | Nhiễu | nhẹ: real / sim | vừa: real / sim | nặng: real / sim |
  |---|---|---|---|
  | fog | 0.78 / 0.86 | 0.52 / 0.52 | 0.06 / 0.07 |
  | motion_blur | 0.93 / 0.90 | 0.89 / 0.86 | 0.83 / 0.82 |
  | beam_missing | 0.74 / 0.80 | 0.54 / 0.62 | 0.33 / 0.43 |
  | cross_sensor | 0.39 / 0.53 | 0.17 / 0.34 | 0.02 / 0.06 |

  - **Thứ hạng giống nhau:** tương quan Spearman giữa 12 ô của real và sim là 0.99. Cả hai bên đều xếp từ nhiễu ít hại đến nhiễu nhiều hại theo cùng một thứ tự: motion_blur, rồi beam_missing, rồi fog và cross_sensor.
  - **Fog và motion_blur:** sim khớp real, mỗi ô lệch không quá 0.08.
  - **Nhiễu làm mất tia (beam_missing, cross_sensor):** sim **bền hơn real** 0.06–0.17 ở mọi mức. Trung bình 12 ô, real giữ lại 0.52 còn sim 0.57. Điều này khớp với mục 1.2: mỗi tia của CARLA sạch, không nhiễu khoảng cách, nên ít tia hơn vẫn đủ để phát hiện vật. Đây là suy luận của nhóm, chưa kiểm chứng.
  - **Kết luận cho báo cáo:**
    - Dùng sim để **xếp hạng** độ bền theo loại nhiễu thì được.
    - Với nhiễu làm mất tia, sim **ước lượng thấp** mức sụt mAP.
  - **Fog:** ở cùng mức sương, sim bị dời điểm nhiều hơn real khoảng 1.4 lần (đo trên scene-0061). Dù vậy, mAP giữ lại vẫn gần nhau.
  - **Hai lỗi đã gặp và đã sửa:**
    - `[::2]` của cross_sensor phụ thuộc vào thứ tự điểm. Real lưu điểm theo lần bắn, CARLA lưu theo ring, nên cùng một dòng code cho hai kiểu hình học khác nhau. Cách sửa là chọn ring trực tiếp, cho kết quả giống hệt code gốc trên real.
    - Intensity của CARLA có trung vị khoảng 248, real khoảng 9. Thang này không ảnh hưởng fog, vì trong công thức của Robo3D nó tự triệt tiêu.
  - **Giới hạn:**
    - Tỉ lệ giữ lại tính trên mAP gộp 8 lớp. Ở sim, các lớp có asset kém kéo mAP sạch xuống thấp (barrier 0.054, bicycle 0.0).
    - Mới có 4 trên 8 loại nhiễu của Robo3D.
    - Mức motion_blur lấy từ script SemanticKITTI-C.
    - Mới đo một lần, chưa có khoảng tin cậy.

### 1.2 LiDAR của CARLA "sạch" hơn LiDAR thật, nên sim dễ hơn real
- **Hiện trạng:**
  - Trên 10 scene (404 keyframe), mAP gộp của real là 0.409, của sim là 0.265:
    - car gần bằng nhau (0.738 so với 0.705).
    - pedestrian sim **dễ hơn** real (0.707 so với 0.603).
    - Các lớp có asset kém thấp hơn hẳn: barrier 0.571 so với 0.054, bus 0.401 so với 0.158, cone 0.367 so với 0.160.
    - **Số mẫu đủ lớn:** mỗi lớp có từ 163 GT (bicycle, real) đến 5108 GT (car), trải trên 3–10 scene. Kết quả 10 scene không bị nhiễu do mẫu nhỏ như phép so 3 scene ở mục 2.1. Riêng barrier chỉ có ở 3 scene, cone ở 4 scene.
  - Sim bền hơn real khi mất tia (mục 1.1).
  - CARLA 1.0 mặc định bỏ ngẫu nhiên 45% số điểm (`dropoff_general_rate 0.45`) cộng thêm một lớp bỏ theo cường độ, và không thêm nhiễu khoảng cách (`noise_stddev 0`) ([FLidarDescription](https://carla.org/Doxygen/html/de/d6f/structFLidarDescription.html), [RayCastLidar.cpp](https://carla.org/Doxygen/html/df/dec/RayCastLidar_8cpp_source.html)).
  - Số điểm mỗi sweep khớp với dữ liệu thật là nhờ cơ chế bỏ điểm này, không phải nhờ dual return ([HDL-32E datasheet](https://platformselect.autonomoustuff.com/wp-content/uploads/2019/05/HDL-32E_Datasheet_whitelabel.pdf): 695k điểm/s single return, 1.39 M dual).
- **Người khác làm gì:**
  - TUM đo được khoảng cách sim–real khoảng 14% AP. Thêm một mô hình nhiễu đơn giản là khoảng cách giảm ([2303.01899](https://arxiv.org/abs/2303.01899)).
  - Cách bỏ điểm của CARLA bị nhận xét là thô: chỉ xoá bớt điểm, không phụ thuộc vật liệu hay góc chiếu ([2209.10986](https://arxiv.org/abs/2209.10986)).
  - Một số hướng khác: học mô hình bỏ tia từ dữ liệu ([PCGen 2210.08738](https://arxiv.org/abs/2210.08738)), làm nhiễu điểm lúc train ([JiSAM 2503.08422](https://arxiv.org/abs/2503.08422)), căn đặc trưng giữa hai miền ([2202.02666](https://arxiv.org/pdf/2202.02666v2)).
- **Hướng xử lý:**
  - Thử trên 1–2 scene với `noise_stddev > 0`, giá trị lấy theo độ chính xác trong datasheet.
  - Hoặc áp nhiễu của Robo3D ở mục 1.1 lên LiDAR sim.
  - Sau đó so lại tỉ lệ số điểm và chênh lệch mAP.
  - Nếu không kịp, ghi vào phần giới hạn của báo cáo.
  - Lưu ý: con số 14% là của bộ dữ liệu và detector trong bài kia, không áp thẳng vào dự án này được.

### 1.3 Đánh giá bằng 1 sweep, trong khi config chuẩn dùng 10
- **Hiện trạng:**
  - Config nuScenes của mmdet3d nạp 10 sweep (`LoadPointsFromMultiSweeps sweeps_num=10`).
  - Dự án chỉ lưu LiDAR ở các keyframe, nên cả sim lẫn real đều chạy 1 sweep.
  - Phép so sim–real vẫn công bằng, nhưng mAP tuyệt đối thấp hơn các số công bố.
- **Người khác làm gì:** không tìm riêng. Đây là cách đánh giá chuẩn theo config của mmdet3d.
- **Hướng xử lý:**
  - Replay đã tick đúng theo từng sweep 20 Hz, nên chỉ cần lưu thêm 9 tick trước mỗi keyframe.
  - Chi phí: chạy lại 50 pass nhãn, khoảng 3.5 giờ và khoảng 200 MB mỗi pass.
  - Chỉ làm nếu còn thời gian.

---

## Mức 2: chất lượng dữ liệu, có cách rẻ

### 2.1 Bản đồ không khớp (Town10 / OSM so với nuScenes)
- **Hiện trạng:**
  - Town10 không phải Boston hay Singapore.
  - OSM thiếu làn đỗ xe, vỉa hè và nhà.
  - Bãi đỗ xe và đèn giao thông gây lỗi.
- **Người khác làm gì:**
  - **Không tìm thấy công cụ chuyển nuScenes sang OpenDRIVE.**
  - Các hướng phổ biến: dựng map bằng [RoadRunner](https://in.mathworks.com/help/roadrunner/ug/export-to-carla.html), chuyển OSM sang xodr ([OpenTwinMap](https://arxiv.org/pdf/2511.21925) nhận xét bộ chuyển có sẵn của CARLA còn hạn chế), hoặc dựng lại bằng mạng nơ-ron ([Cam2Sim](https://arxiv.org/pdf/2607.04770)).
  - Thread [NVIDIA NuRec](https://forums.developer.nvidia.com/t/missing-map-xodr-opendrive-and-related-map-metadata-for-usdz-exported-scene-in-carla-nurec-pipeline/370611) cũng xác nhận chưa có công cụ làm sẵn.
  - [StyleVLA](https://arxiv.org/pdf/2603.09482) không sửa map mà **loại các frame lệch map**, ví dụ khi xe spawn ra ngoài đường.
- **Hướng xử lý:** làm như StyleVLA. `replay.py` đã có `vehicles_on_driving_lane_pct`, chỉ cần đặt ngưỡng để loại hoặc gắn cờ frame.
- **Đã làm, 2026-12-10:** [map_check.py](map_check.py) hỏi map CARLA xem tâm mỗi xe được replay rơi vào loại làn nào ở từng keyframe. Phép đặt anchor giống replay.py. Kết quả lưu ở `out/p5v2/map_check.md` và `map_check_map.json`.
  - **Mức độ:** 40% box xe (3783/9392) nằm ngoài đường.
    - 2254 box không trúng làn nào (nhà, cỏ), 1488 box trên vỉa hè, 41 box trên dải phân cách.
    - Không box nào trúng làn Parking. Có vẻ Town10 không có loại làn này, nên xe đỗ của nuScenes rơi lên vỉa hè.
    - Theo scene, tỉ lệ box xe nằm trên đường từ 36% (0916, bãi đỗ xe) đến 89% (0757).
  - **Lọc theo tỉ lệ xe ngoài đường trong frame** (tính trên cùng các frame cho cả real và sim):

  | Frame giữ lại | Số frame | Số scene | mAP real | mAP sim | Gap |
  |---|---|---|---|---|---|
  | tất cả | 404 | 10 | 0.409 | 0.265 | 0.144 |
  | ≤ 50% xe ngoài đường | 320 | 9 | 0.400 | 0.277 | 0.123 |
  | ≤ 25% xe ngoài đường | 160 | 8 | 0.422 | 0.324 | 0.098 |
  | mọi xe trên đường | 5 | 2 | — | — | quá ít frame, bỏ qua |

  - **Đọc kết quả:**
    - Lọc càng chặt thì khoảng chênh càng nhỏ: từ 0.144 xuống 0.098 ở ngưỡng 25%.
    - Phần thu hẹp chủ yếu đến từ các lớp xe. Ở ngưỡng 25%, AP sim / real của car là 0.778 / 0.667, của truck là 0.392 / 0.357.
    - Barrier và cone vẫn lệch, vì lỗi ở đó là do asset (mục 2.2).
    - Kết luận: map lệch giải thích khoảng 1/3 khoảng chênh.
  - **Lưu ý:** lọc frame cũng làm đổi tập scene và số vật mỗi lớp. Ví dụ bus còn ít mẫu, và phần lớn scene-0916 bị loại. Vì vậy cần đọc như một xu hướng, chưa phải phép đo chính xác.
  - **Lỗi đã gặp và đã sửa:** truy vấn `get_waypoint(lane_type=Any)` trả về một trong các làn chồng nhau, thường không phải làn Driving. Kết quả là tỉ lệ trên làn Driving thấp hơn số của replay 4–16 điểm phần trăm. Cách sửa là hỏi từng loại làn, Driving trước. Sau khi sửa, số khớp đúng với replay ở cả 10 scene.
- **Thử hướng B (anchor tốt hơn), 2026-12-10:** [anchor_search.py](anchor_search.py), kết quả ở `out/anchor_search/anchor_search.md`. Map được dựng ở phía client từ OpenDRIVE, không render.
  - **Phạm vi:** 3 town có trên pod (Town10HD_Opt, Town12, Town15) × 2 cách chấm điểm:
    - `current`: cách replay đang dùng.
    - `center`: phần điểm của ego chỉ được tính khi ego nằm trong nửa giữa của làn.
  - **Kiểm tra đối chiếu:** Town10 với `current` cho ra đúng anchor và đúng tỉ lệ ego/xe trên làn của batch hiện tại.
  - **Chỉ số gộp** = trung bình của (% ego nằm giữa làn) và (% box xe nằm trên đường). Bảng dưới là trung bình 10 scene.

  | Cách chọn | Ego trên làn | Ego giữa làn | Xe trên đường | Chỉ số gộp |
  |---|---|---|---|---|
  | Town10 + current (đang dùng) | 92 | 60 | 60 | 59.6 |
  | Town10 + center | 93 | 68 | 60 | 63.8 |
  | Chọn town + điểm tốt nhất cho từng scene | — | — | — | 75.1 |

  - **Lựa chọn tốt nhất theo scene:**
    - Town12 cho 0103, 0796, 0916, 1077, 1094, 1100.
    - Town15 cho 0757.
    - Town10 + center cho 0061, 0655.
    - Town10 giữ nguyên cho 0553.
    - Các scene tăng nhiều nhất: 0796 (46 → 85), 0757 (64 → 84), 0061 (52 → 76).
  - **Giới hạn:**
    - Con số 75.1 chọn trên chính chỉ số đem ra đo, nên hơi lạc quan.
    - "Ego giữa làn" đo không đúng ở nút giao, vì `get_waypoint` trả về một trong các làn chồng nhau. Ví dụ 0757 với Town10 + center đo ra chỉ 10%.
    - Bãi đỗ xe (0916) vẫn chỉ khoảng 35–44% xe nằm trên đường, vì không town nào có bãi đỗ khớp.
  - **Chưa kiểm tra:**
    - Ảnh render trên Town12 và Town15. Đây là map lớn có cao độ (anchor ở z ≈ 360–370 m) và tile được nạp dần.
    - VRAM: lên 14.8 GB khi load hai map này.
    - `ground_snap` trên địa hình có cao độ.
    - Phong cảnh có hợp với Boston và Singapore không.
  - **Render thử 0796 trên Town12 (RGB, 2026-12-10):** replay đã có `--map` và `--anchor-pose`.
    - Lần 1 hỏng: đường dốc lên khoảng 8 m trên 200 m, nhưng ego giữ z của anchor nên camera chui xuống dưới đường. `ground_snap` chỉ tìm được mặt đất cho 260/716 box.
    - Sửa bằng `follow_road` trong replay.py: nâng z của ego và mọi track theo cao độ đường dưới nó (pitch chưa đổi theo độ dốc).
    - Lần 2 đạt: `ground_snap` 716/716, median |dz| 0.54 m. Ego 100% trên làn, xe 61%. Ảnh cho thấy cao tốc có dải phân cách, xe nằm trên mặt đường. VRAM 14 GB.
    - Còn lại: chưa chạy LiDAR, nhãn, detect; chưa thử Town15. Vì `follow_road` cũng chạy trên Town10, nếu batch chạy lại thì z sẽ khác batch cũ một chút ở chỗ đường dốc.
  - **Render thử 0757 trên Town15 (anchor `center`, RGB, 2026-12-10):** render chạy đúng, ảnh có đường và ngã ba trong rừng thưa, VRAM 12 GB. Tuy vậy kết quả kém hơn Town10, nên 0757 giữ Town10:

    | 0757 | Town10 (batch) | Town15 |
    |---|---|---|
    | Box tìm được mặt đất | 550/563 | 443/563 |
    | Xe con lệch khỏi đường | 16.5% | 35% |
    | Xe con lơ lửng hoặc lún | 0% | 27.6% |
    | Bus lệch khỏi đường | 0% | 66% |

    - Chỉ số gộp chọn Town15 chỉ vì "ego giữa làn" của Town10 đo ra thấp (10–40%). Số này đo sai ở nút giao (xem Giới hạn ở trên); ngược lại, tỉ lệ xe trên đường của Town10 cao hơn hẳn (88 so với 69).
    - Xe lún hoặc lơ lửng có lẽ là các xe nằm ngoài đường trên sườn đất: chỗ đó đất cao hơn mặt đường quá 2 m nên tia dò không gặp. Chưa kiểm tra từng xe.
    - Kết luận: trước khi chạy lại batch, phải chọn town theo tỉ lệ xe trên đường, không theo chỉ số gộp.
  - **Việc A: pass clean có LiDAR và nhãn trên Town12, 2026-12-10.**
    - **Scene chọn:** 0103, 0796, 1094. Đây là các scene mà tỉ lệ xe trên đường tăng từ 10 điểm trở lên và ego trên làn không giảm. Anchor lấy từ Town12/`current`.
    - **Đầu ra:** `out/p5town12`. Mốc so sánh `out/p5town10_3` là symlink tới pass clean của 3 scene này trong batch Town10.
    - `ground_snap`: 2035/2035, 716/716 và 1750/1751 box tìm được mặt đất.

    | 3 scene, 120 frame | mAP real | mAP sim | Gap | Trung bình \|gap\| theo scene |
    |---|---|---|---|---|
    | Town10 (batch) | 0.315 | 0.219 | 0.096 | 0.161 |
    | Town12 | 0.315 | 0.312 | 0.003 | 0.147 |

    | Scene | Gap Town10 | Gap Town12 |
    |---|---|---|
    | 0103 | -0.097 | -0.032 |
    | 0796 | 0.255 | 0.258 |
    | 1094 | 0.131 | -0.150 |

    - **mAP sim tăng ở các lớp:** bus 0.001 → 0.105 (real 0.479), motorcycle 0.061 → 0.309 (real 0.146), traffic_cone 0.012 → 0.406 (real 0.0). Car giảm từ 0.746 xuống 0.701, gần với real 0.703 hơn.
    - **Cách đọc:**
      - Gap gộp gần 0 phần lớn là do các scene bù trừ cho nhau: 1094 vượt quá real, còn 0796 không đổi.
      - Trung bình |gap| theo scene chỉ giảm nhẹ, từ 0.161 xuống 0.147.
      - Kết luận an toàn: đặt đúng map giúp xe lớn và cone lên đường, nên mAP sim tăng khoảng 0.09. Nhưng 3 scene × 40 frame quá ít để nói gap đã đóng lại.
    - **Lưu ý:** mAP real giống hệt nhau ở hai bên vì dùng cùng frame thật. Đây là phép kiểm tra rằng hai bên đo trên cùng tập frame.
    - **Điểm lạ ở cone (sim 0.41, real 0.0) chỉ là nhiễu do mẫu nhỏ.**
      - Cone chỉ xuất hiện ở scene 0103.
      - Số GT cone có ít nhất 1 điểm: real 35, sim Town10 37, sim Town12 23.
      - Số phát hiện có score ≥ 0.3: real 9, sim Town10 5, sim Town12 7.
      - Với vài phát hiện như vậy, AP nhảy giữa 0 và 0.4 chỉ vì vài box khớp hay không khớp. Town12 còn ít GT hơn vì có cone không nhận được điểm LiDAR nào.
      - Nếu bỏ cone khỏi mAP: real 0.367, sim Town10 0.254 (gap 0.114), sim Town12 0.296 (gap 0.071).
      - **Con số nên đưa vào báo cáo:** đổi map làm gap giảm từ 0.114 xuống 0.071 (không tính cone), chứ không phải từ 0.096 xuống 0.003.
  - **Muốn dùng phải làm thêm:** chạy lại batch với map của từng scene (khoảng 4.5 giờ), rồi detect và evaluate.

### 2.2 Kích thước asset lệch nhãn thật (walker, barrier, cone, proxy)
- **Hiện trạng:**
  - Chỉ có một mẫu barrier và dáng cone khác thật.
  - Các loại vật không có asset phải dùng proxy.
  - AP của barrier và cone trên sim thấp hơn real.
- **Người khác làm gì:**
  - [Synth It Like KITTI 2502.15076](https://arxiv.org/pdf/2502.15076) gặp bbox CARLA sai kích thước tùy blueprint. Họ thay bằng kích thước đo từ nhiều lần quét LiDAR, lưu vào JSON, không phải build lại CARLA. Bài này cũng nhắc rằng kích thước xe trung bình khác nhau giữa các vùng làm detector khó tổng quát hoá.
  - [2309.06547](https://arxiv.org/pdf/2309.06547) gặp một loại xe có bbox extent bằng 0.
- **Hướng xử lý:**
  - Lập một bảng: mỗi blueprint đang dùng, kích thước đo được so với kích thước nhãn nuScenes.
  - Dùng bảng đó để giải thích AP của barrier và cone trong PHASE_5.
- **Đã làm, 2026-12-10:** [asset_sizes.py](asset_sizes.py), pass `nuscenes-none-clear` của 10 scene, kết quả ở `out/p5v2/asset_sizes.md`.
  - **Cách đọc bảng:** kích thước tính bằng mét, là trung vị theo từng instance. "Lệch" là trung vị của |blueprint − nuScenes| theo từng cạnh.

  | Lớp | Instance | Số blueprint dùng | nuScenes D × R × C | Blueprint D × R × C | Lệch D / R / C | AP real / sim |
  |---|---|---|---|---|---|---|
  | car | 390 | 10 | 4.59 × 1.97 × 1.65 | 4.55 × 1.92 × 1.60 | 0.10 / 0.09 / 0.08 | 0.738 / 0.705 |
  | pedestrian | 226 | 32 | 0.75 × 0.64 × 1.76 | 0.85 × 0.56 × 1.85 | 0.07 / 0.08 / 0.10 | 0.603 / 0.707 |
  | motorcycle | 20 | 4 | 2.07 × 0.68 × 1.47 | 2.04 × 0.80 × 1.59 | 0.13 / 0.22 / 0.15 | 0.180 / 0.097 |
  | bicycle | 15 | 3 | 1.79 × 0.55 × 1.17 | 1.66 × 0.58 × 1.62 | 0.17 / 0.06 / **0.47** | 0.082 / 0.000 |
  | truck | 28 | 2 | 5.77 × 2.28 × 2.22 | 6.36 × 2.35 × 2.43 | 0.82 / 0.29 / 0.43 | 0.329 / 0.237 |
  | bus | 15 | 1 | 11.08 × 2.91 × 3.42 | 8.18 × 3.16 × 3.41 | **2.90** / 0.28 / 0.24 | 0.401 / 0.158 |
  | traffic_cone | 107 | 2 | 0.44 × 0.42 × 0.76 | 0.45 × 0.40 × 1.18 | 0.06 / 0.05 / **0.42** | 0.367 / 0.160 |
  | barrier | 95 | 1 | 2.07 × 0.65 × 1.08 | 1.21 × 0.38 × 1.07 | **0.86 / 0.27** / 0.06 | 0.571 / 0.054 |

  - **Đọc kết quả:**
    - Car và pedestrian có kích thước khớp (lệch ≤ 0.1 m) và có nhiều mẫu (10 và 32 blueprint). AP sim của hai lớp này bằng hoặc cao hơn real.
    - Các lớp tụt mạnh đều có asset lệch. Barrier chỉ có 1 blueprint, ngắn hơn 42% và mỏng hơn một nửa. Bus chỉ có 1 blueprint, ngắn hơn 2.9 m. Cone cao hơn 55%. Bicycle cao hơn 0.47 m.
    - Kết luận: khoảng chênh mAP theo lớp đi theo độ lệch kích thước asset. Nhãn không sai, vì box nhãn sim lấy đúng kích thước blueprint.
  - **Giới hạn:**
    - Mới so kích thước, chưa so hình dạng. Barrier CARLA trong ảnh là loại rào sọc đỏ trắng; chưa đối chiếu với dạng barrier trong nuScenes.
    - Các lớp ít mẫu (bus 15, bicycle 15) có AP dao động lớn.

### 2.3 Ảnh bị nhòe khi actor dịch chuyển tức thời
- **Hiện trạng:**
  - Camera RGB của CARLA 1.0 không có thuộc tính `motion_blur_*`.
  - Chỉ có `enable_postprocess_effects`, và tùy chọn này tắt **toàn bộ** hậu kỳ ([CARLA docs](https://carla.readthedocs.io/en/0.9.6/cameras_and_sensors/)).
- **Người khác làm gì:**
  - Unreal coi teleport là chuyển động nhanh nên làm nhòe.
  - Cách được báo cáo là tắt motion blur, áp cho mọi thứ ([UE forum 1](https://forums.unrealengine.com/t/setactorlocation-teleport-checkbox-should-also-have-option-to-disable-motion-blur-on-teleport/155910), [UE forum 2](https://forums.unrealengine.com/t/solved-visual-glitch-when-transforming-player-pawn-video/113417)).
  - Không tìm thấy nguồn nào riêng cho CARLA.
- **Đã thử, 2026-12-10:**
  - **Cách thử:** replay 6 s đầu scene-0061, 6 camera, 78 ảnh. Chạy hai lần, chỉ khác dòng `enable_postprocess_effects=False`.
  - **Kết quả:** tắt hậu kỳ làm mất luôn auto exposure, tone mapping và bóng đổ. Ảnh tối hơn hẳn (độ sáng trung bình 49 so với 115), trời cháy trắng, texture có nhiễu lấm tấm. Độ nét Laplacian tăng 7 lần là do nhiễu đó, không phải ảnh nét hơn.
  - **Quyết định:** giữ nguyên hậu kỳ, không chạy lại lượt RGB nào. Ảnh hiện tại không thấy nhòe rõ trên người hay xe (khung t=2.5 s, CAM_FRONT và CAM_BACK).
  - **Chưa thử:** tắt riêng motion blur bằng console variable của UE (`r.MotionBlurQuality 0`). Có thể truyền lúc khởi động server qua `-ExecCmds`, nhưng chưa kiểm tra CARLA 1.0 có nhận cờ này không.

### 2.4 Chưa có template nguy hiểm kiểu cut-in
- **Hiện trạng:** đang có `static_car`, `debris` và `ped_dart`, chưa có xe cắt ngang làn.
- **Người khác làm gì:**
  - [CAT](https://par.nsf.gov//servlets/purl/10477448) biến log thật thành tình huống nguy hiểm bằng cách lấy mẫu lại quỹ đạo theo mức rủi ro. Đây là cách gần nhất với "sinh từ log thật".
  - [KING](https://arxiv.org/pdf/2204.13683) (chạy trên CARLA) và [AdvSim](https://arxiv.org/pdf/2101.06549) tối ưu quỹ đạo qua mô hình xe đạp (bicycle model). STRIVE tối ưu trong không gian ẩn của CVAE và mất vài phút cho mỗi kịch bản.
  - Hướng mới hơn: [ScenGE](https://arxiv.org/html/2508.14527v2) (LLM + Scenic chạy trên CARLA), [IntSim](https://pdf.arxiv.org/pdf/2503.05180), [DeepMF](https://arxiv.org/pdf/2412.17487).
- **Hướng xử lý:**
  - Một cut-in đơn giản: lấy một xe có thật trong log, chèn quỹ đạo đổi làn vào trước ego bằng spline.
  - Tái dùng phần kiểm tra overlap và tốc độ của `static_car`.
  - Không triển khai KING hay AdvSim trước 14/12.

### 2.5 Nhãn "ma" cho vật bị che
- **Hiện trạng:** đã lọc bằng visibility (điểm bề mặt + depth) và `occlusion_filter`. Tỉ lệ ghost đo được ở scene-0061 là 0.188.
- **Người khác làm gì:** [2509.16773](https://arxiv.org/pdf/2509.16773) gặp đúng lỗi bbox CARLA sinh nhãn cho vật nằm sau toà nhà, gây false positive.
- **Hướng xử lý:** giữ cách hiện tại. Đưa tỉ lệ ghost vào bảng kết quả, và kiểm bằng QA (`qa.py`, mục `not_visible`).

---

## Mức 3: giới hạn đã biết, ghi vào báo cáo

### 3.1 Người đi bộ bị dịch chuyển tức thời, dáng đi máy móc
- **Người khác làm gì:**
  - Walker của CARLA di chuyển theo hàm dáng đi toán học ([2308.09080](https://arxiv.org/pdf/2308.09080)).
  - [HABIT](https://arxiv.org/html/2511.19109v1) retarget 4.730 chuyển động SMPL vào CARLA.
  - [AETHER](https://arxiv.org/pdf/2611.37062) dựng lại nuScenes với người biến dạng (OmniRe).
  - [JaywalkerVR](https://arxiv.org/html/2407.04843v1) dùng VR để thu chuyển động người.
- **Đánh giá:** các hướng trên đều là dự án lớn, nên chỉ ghi là giới hạn.

### 3.2 Khoảng cách miền ảnh (sim so với real)
- **Người khác làm gì:**
  - [2211.12873](https://arxiv.org/pdf/2211.12873) đo FID giữa ảnh CARLA và ảnh thật.
  - [2510.10203](https://arxiv.org/pdf/2510.10203v3) chỉ ra FID có giới hạn và đề xuất một metric theo style.
  - [CARLA2Real](https://arxiv.org/html/2410.18238v4) giảm khoảng cách bằng cách biến đổi ảnh.
  - Một luận văn năm 2025 so nuScenes với carlaScenes, nhưng tập trung vào LiDAR.
- **Hướng xử lý:** chỉ đo FID giữa sim và real để báo cáo, không sửa.

### 3.3 Principal point lệch tâm
- **Người khác làm gì:** CARLA không cho đặt trực tiếp principal point ([IBISCape](https://arxiv.org/pdf/2206.13455), [DriveAdapter](https://github.com/OpenDriveLab/DriveAdapter/blob/main/camera_calibration/README.md)). Không tìm thấy cách làm chuẩn.
- **Hướng xử lý:** giữ cách đo và báo cáo phần lệch (`iou_gt_centered`).

### 3.4 Vài frame đầu chỉ thấy bánh xe
- **Người khác làm gì:** **Không tìm thấy** báo cáo CARLA nào trùng triệu chứng. Kết quả tìm kiếm chỉ ra các lỗi vật lý xe ([#4967](https://github.com/carla-simulator/carla/discussions/4967)).
- **Hướng xử lý (chưa có nguồn):** chạy thêm vài tick khởi động sau khi spawn, trước frame đầu tiên được ghi.

### 3.5 mmdet3d chạy theo lô (batch > 1) cho kết quả lệch frame
- **Người khác làm gì:** không thấy issue nào nói lỗi này ([issues](https://www.Github.com/open-mmlab/mmdetection3d/issues), [changelog](https://mmdetection3d.readthedocs.io/en/latest/notes/changelog.html)).
- **Hướng xử lý:**
  - Giữ `batch_size=1`. Box đã được kiểm tra khớp tới 0.1 m.
  - Nguyên nhân gốc vẫn chưa rõ.

---

## Mức 0: đã xử lý đúng hướng

| Vấn đề | Cách dự án làm | Nguồn xác nhận hướng đi |
|---|---|---|
| Radar báo vận tốc 0 cho actor teleport | `v_track` tính vận tốc từ track ([rig.py](rig.py)) | CARLA tính vận tốc radar từ vị trí ở tick trước ([Radar.cpp](https://carla.org/Doxygen/html/d5/d99/Radar_8cpp_source.html)). `set_target_velocity` trễ 2 frame ([API](https://carla.readthedocs.io/en/0.9.11/python_api/)). C-Shenron cũng thấy vận tốc radar CARLA đo sai ([paper](https://wcsng.ucsd.edu/files/c-shenron_paper.pdf)). |
| Instance id ≠ actor.id | Lập bảng ánh xạ id → actor ngay lúc capture | [Docs CARLA](https://carla.readthedocs.io/en/latest/tuto_G_instance_segmentation_sensor/). [Blog](https://jsp-coding.tistory.com/55) gặp cùng lỗi và phải patch `ActorRegistry.cpp`. `GetUniqueID` bị tái sử dụng sau khi object bị huỷ ([UE API](https://dev.epicgames.com/documentation/unreal-engine/API/Runtime/CoreUObject/UObjectBase/GetUniqueID)). Rủi ro: phải lập lại bảng sau mỗi lần respawn. |
| Vulkan hết VRAM hoặc rò bộ nhớ (UE5) | Restart server mỗi scene (`scripts/restart_carla.sh`) | [UE 5.6 leak](https://forums.unrealengine.com/t/memory-leak-in-ue-5-6-in-linux/2684392), [UE 5.5+ GPU leak](https://forums.unrealengine.com/t/ue-5-5-gpu-memory-leak/2681066), [OOM](https://forums.unrealengine.com/t/failed-to-allocate-device-memory-leads-to-fatal-error/2571494), [UE 5.8 + 3090 Ti](https://forums.unrealengine.com/t/ue-5-8-release-instant-vulkan-crash-vk-error-device-lost-on-linux-with-rtx-3090-ti-nvidia-driver/2729632/9.md). Driver chỉ trả bộ nhớ khi device bị huỷ, và chưa có bản sửa phía engine. |
| Vật lơ lửng hoặc chìm (cầu thang, cầu) | `ground_snap` dùng `world.cast_ray` ([replay.py](replay.py)) | Diễn đàn chỉ khuyên nâng z rồi thả rơi ([UE](https://forums.unrealengine.com/t/why-do-my-spawned-characters-fall-through-the-map/483193.md), [Panda3D](https://discourse.panda3d.org/t/actor-falls-through-ground/14068)). Cách của dự án chính xác hơn. Không có nguồn nào riêng cho CARLA. |
| Hướng mặt trời trong pass glare | `sun_azimuth_angle = anchor_yaw` | Đã kiểm tra bằng mắt trên ảnh t=0 ([PHASE_5.md](PHASE_5.md)). |

---

## Thứ tự làm trước 14/12

**Đã xong (10/12):** 1.1(a) và 1.2 (Robo3D), 2.3 (motion blur, quyết định giữ), 2.1 (map_check và lọc frame), 2.2 (bảng asset), render thử Town12 và Town15.

**Kế hoạch còn lại (cập nhật 10/12):**

| Ngày | Việc | Người | Cần CARLA | Xong khi |
|---|---|---|---|---|
| 10/12 | ~~**A:** pass clean của 0103, 0796, 1094 trên Town12, detect, evaluate~~ **Xong**: không tính cone thì gap giảm từ 0.114 xuống 0.071 (xem 2.1) | Claude | Có | Xong |
| 10/12 | Chép về máy: `out/p5town12`, `out/p5town10_3`, vài ảnh render thử Town12/15; kiểm tra bản sao `out/p5v2` | Claude | Không | File có ở máy |
| 10/12 | **Tắt pod** sau khi chép xong | Nhóm | — | Pod ở trạng thái stopped |
| 10–11/12 | Commit nhánh `phase-5-results` (replay `--map`/`--anchor-pose`/`follow_road`, anchor_search, map_check, asset_sizes, test), mở PR | Claude, khi nhóm đồng ý | Không | PR merged |
| 11–12/12 | ~~QA: chấm 220 sheet, chạy `qa.py score`~~ **Xong** (`qa.py merge --split qa`, kết quả `qa/qa_score.json`): đạt 34%, lỗi chính là xe trên vỉa hè (41%), box lệch 9%, thiếu nhãn 0.5%; kappa −0.24 nên tỉ lệ đạt chỉ là ước lượng thô. Fog bị ghi "không thấy sương" ở 13/20 sheet | Nhóm | Không | Xong |
| 11–13/12 | Báo cáo: kết quả chính là Robo3D (1.1) và mAP theo lớp (1.2); giải thích gap bằng asset (2.2), map (2.1, cả kết quả A); Mức 3 vào phần giới hạn; 1.3 ghi là giới hạn | Nhóm | Không | Bản nháp đủ mục |
| 13/12 | Đọc lại, chốt số liệu với file json, nộp trước 14/12 | Nhóm | Không | Nộp |

**Không làm trước 14/12** (ghi vào phần hướng phát triển của báo cáo):
- 1.3 (10 sweep): mất 3.5 giờ render. Không đổi kết luận so sánh sim với real.
- 2.4 (cut-in): code mới, phải render lại và QA lại.
- `r.MotionBlurQuality 0`: đã quyết giữ hậu kỳ.
- Chạy lại toàn bộ batch trên map của từng scene: kết quả A chỉ áp dụng cho 3 scene. Nếu làm thì phải chọn scene theo tỉ lệ xe trên đường, không theo chỉ số gộp (xem 0757 ở 2.1).
