# Phase 5: Biến thể, tình huống nguy hiểm, nhãn (tóm tắt để làm tiếp)

Phase 5 trong [PLAN.md](PLAN.md): từ mỗi scene nuScenes, sinh nhiều biến thể (thời tiết, góc camera, tình huống nguy hiểm) và nhãn theo từng frame, kèm manifest cho metric nhóm C và D.
**Trạng thái (10/12/2026):** batch đủ 10 scene mini đã xong vào `out/p5v2` trên Pod RTX 3090 (CARLA 1.0): 104/104 biến thể, không lỗi. Manifest: `out/p5v2/manifest.json` / `.md`.
Định dạng nhãn và các ngưỡng: [docs/label_spec.md](docs/label_spec.md).

## Cách chạy

```bash
# cả batch: mọi scene × mọi biến thể trong variants.yaml; bật lại server trước mỗi scene
python export.py run --dataroot /workspace/data/nuscenes --variants variants.yaml \
    --out out/p5v2 --restart /workspace/restart_carla.sh
# gom nhãn thành manifest.json + manifest.md (nhóm C, D)
python export.py manifest --dataroot /workspace/data/nuscenes --out out/p5v2
```

- Chạy lại đúng lệnh `run` sẽ bỏ qua các biến thể đã có `summary.json`, nên có thể dừng giữa chừng rồi chạy tiếp. `summary.json` được ghi cuối cùng, vì vậy biến thể bị lỗi giữa chừng sẽ được chạy lại.
- Một biến thể lỗi (exit khác 0) được bật lại server và chạy thêm một lần.
- `--scenes scene-0061 ...` để chạy một phần.
- `restart_carla.sh` và `setup_pod.sh` nằm trong [scripts/](scripts/), copy sang `/workspace` theo [SET_UP_CARLA1.md](SET_UP_CARLA1.md) Bước 5.5. Nếu `restart_carla.sh` không bật được server, biến thể đó tính là một lần thử lỗi, batch chạy tiếp.
- Lượt thời tiết chỉ chạy khi lượt nhãn của nó đã xong. Lượt nhãn lỗi cả hai lần thì các lượt thời tiết đi kèm bị bỏ qua (log ghi `label pass ... failed`); chạy lại lệnh `run` sẽ thử lại cả nhóm.

Output: `out/p5v2/<scene>/<rig>-<hazard>-<weather>/` chứa `sensors/t<time>/` (ảnh, depth, instance, LiDAR, radar), `labels.json`, `summary.json`, `replay.log`.

## Biến thể (`variants.yaml`)

Mỗi run là một cặp (rig, hazard) đi với một danh sách thời tiết. Thời tiết đầu tiên là **lượt nhãn**: render đủ rig (RGB, instance, depth, LiDAR, radar) và ghi `labels.json`. Các thời tiết còn lại chỉ render RGB và dùng lại nhãn đó (`{"labels_from": ...}`), đúng như bước 4 trong PLAN.md: actor, rig và quỹ đạo giống hệt nhau nên nhãn không đổi.

| Run | Thời tiết | Ghi chú |
| --- | --- | --- |
| `nuscenes` × `none` | clear, rain, fog, night, glare | Rig gốc của nuScenes, không chèn gì |
| `yaw10_up30` × `none` | clear | Mọi camera quay thêm 10° yaw, mọi sensor nâng 0.3 m (`rig.offset_rig`) |
| `nuscenes` × `static_car` | clear, rain | Xe hỏng đứng trong làn ego |
| `nuscenes` × `debris` | clear | Tấm carton dẹt (`static.prop.creasedbox01`, cao 0,06 m) trong làn ego: vật cản thấp |
| `nuscenes` × `ped_dart` | clear, rain | Người bước ra từ sau xe tải đỗ, 2.8 m ngang, 1.5 m/s |

- Mỗi scene ban ngày có 11 biến thể, 5 lượt nhãn. Scene ban đêm (1077, 1094, 1100) bỏ `night` và `glare` (`day_only`), còn 9 biến thể.
- Tổng 10 scene: 104 biến thể, 50 lượt nhãn.
- `occlusion_filter: true` (pilot): bỏ camera entry có visibility < 0.1.

## Pipeline

1. **Thời tiết** (`replay.py --weather`): ghi đè từng trường của `carla.WeatherParameters`. `sun_azimuth_angle: ego_front` nghĩa là mặt trời ở hướng ego0 nhìn tới (bóng chói ở glare).
2. **Góc nhìn** (`--rig-offset`): cộng yaw / pitch / FOV vào mọi camera, z vào mọi sensor. Khi đó extrinsic nuScenes không còn đúng, nên rig bỏ các khóa dùng cho 2D IoU so với GT.
3. **Tình huống nguy hiểm** ([hazards.py](hazards.py)): template `static` (vật đứng trong làn ego, đuôi chạm mũi ego tại `t_hit`) và `ped` (người bước ra trước xe tải đỗ ở phía lề, tới đường ego đúng `t_hit`). `hazards.select` thử `t_hit` từ giây thứ 4, bước 0.5 s, và giữ thời điểm đầu tiên hợp lệ (điều kiện ở label spec mục 5). Lề đường theo thành phố: Singapore lái bên trái. Ego chạy open-loop nên TTC = `t_hit − t` đúng theo cấu tạo.
4. **Nhãn** (`export.frame_labels`, tại mỗi keyframe 2 Hz): box 3D theo actor render và theo kích thước annotation, bbox 2D và RLE lấy từ ảnh instance, visibility (lưới 5×5 điểm trên 6 mặt box, đối chiếu ảnh instance và depth), số điểm LiDAR / radar trong box, vai trò hazard và TTC.
5. **Mask chưa gán nhãn** (`unlabeled`): các mask xe / người (semantic tag 12–19) không thuộc actor nào. Dùng cho miss rate.
6. **Manifest** (`export.py manifest`): mỗi scene có retention theo category và lý do bỏ (không có blueprint, spawn lỗi, bị lọc), survival theo lượt nhãn và theo camera, ghost rate, tier, histogram category so với nuScenes, thông tin hazard (TTC lúc camera thấy lần đầu, camera nào thấy, số điểm LiDAR / radar lớn nhất).

## Lưu ý kỹ thuật

| Vấn đề | Cách xử lý |
| --- | --- |
| Town 10 có xe đỗ sẵn, không có trong cảnh thật, thành vật không nhãn | Bỏ layer `ParkedVehicles` khi chạy biến thể |
| CARLA 1.0: Town 10 còn khoảng 150 xe / xe đạp là static mesh **ngoài** layer đó, gây 10–25 mask không nhãn mỗi frame | `replay.py` ẩn chúng bằng `enable_environment_objects(..., False)`. Batch đầu (`out/p5`, local `out_phase5/`) chạy trước bản sửa nên **không dùng**. scene-0061 trên `out/p5v2`: 19.59 → **0.0** mask/frame |
| Người đi bộ bị teleport nên đứng yên, không có animation | Gửi thêm `WalkerControl` theo vận tốc của quỹ đạo |
| Nhiều người đi bộ cùng kích thước nên cùng một model | `pick_blueprint` chọn trong các blueprint vừa cỡ (lệch ≤ 0.1 m) theo hash của `instance_token` |
| VRAM: một server chạy nhiều replay liên tiếp có thể bị Vulkan `Out Of Memory` trên card 24 GB | `--restart` bật lại server trước mỗi scene và trước lần chạy lại một biến thể lỗi |
| Hướng mặt trời `ego_front`: giả định `sun_azimuth_angle` dùng chung yaw của world CARLA | **Đúng** (xem ảnh 10/12): ở t = 0, CAM_FRONT của scene-0553 và 0757 chói trắng sát chân trời, ảnh clear thì không. Mặt trời đứng yên theo hướng ego0, nên khi xe rẽ (scene-0061) chỗ chói chuyển sang camera bên / sau. Đây là chủ ý, không phải lỗi |
| UE5 làm nhòe (motion blur) xe đang chạy, ví dụ CAM_BACK scene-0553 ở cả clear lẫn glare | Chưa xử lý. Có thể tắt motion blur của camera (thuộc tính `motion_blur_*` của blueprint camera) rồi chạy lại. Ghi vào QA |

**Thời gian** (RTX 3090, mức Epic): lượt nhãn khoảng 4 phút, lượt chỉ RGB khoảng 1 phút, mỗi scene ban ngày khoảng 27 phút, cả batch khoảng 4.5 giờ.

## Kết quả trên 10 scene mini

Số đo từ `out/p5v2/manifest.md`. Cột "trước → sau" và "ghost" lấy từ lượt nhãn `nuscenes-none-clear`. Ghost = tỉ lệ nhãn không có pixel nào và không có điểm LiDAR nào.

| Scene | Biến thể | Frame có nhãn | Nhãn trước → sau | Ghost | Mask không nhãn / frame | static_car | ped_dart | debris |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0061 | 11 | 195 | 4600 → 3735 | 0.188 | 0.0 | không đặt được | 6.0 s, 2.45 | 4.0 s, 3.5 |
| 0103 | 11 | 200 | 2035 → 1877 | 0.078 | 0.0 | 18.0 s, 7.6 | 4.5 s, 2.5 | 4.0 s, 3.0 |
| 0553 | 11 | 205 | 1909 → 1628 | 0.147 | 0.0 | không đặt được | không đặt được | không đặt được |
| 0655 | 11 | 205 | 2274 → 1909 | 0.161 | 0.0 | 4.0 s, 4.0 | 6.0 s, 2.7 | 4.0 s, 2.95 |
| 0757 | 11 | 205 | 563 → 538 | 0.044 | 0.0 | không đặt được | không đặt được | không đặt được |
| 0796 | 11 | 200 | 716 → 532 | 0.257 | 0.0 | 4.0 s, 4.0 | 4.0 s, 1.9 | 4.0 s, 1.9 |
| 0916 | 11 | 205 | 2406 → 1794 | 0.254 | 0.0 | 4.0 s, 4.0 | 14.5 s, 4.6 | 4.0 s, 4.0 |
| 1077 | 9 | 205 | 898 → 736 | 0.18 | 0.0 | không đặt được | 12.0 s, 1.55 | 16.0 s, 1.05 |
| 1094 | 9 | 200 | 1751 → 1556 | 0.111 | 0.0 | không đặt được | 9.5 s, 2.5 | 11.5 s, 5.0 |
| 1100 | 9 | 200 | 956 → 902 | 0.056 | 0.0 | không đặt được | không đặt được | không đặt được |

Tổng: 104 biến thể, 50 lượt nhãn, 2020 frame có nhãn, không lượt nào lỗi. 1077, 1094, 1100 là scene đêm nên không có biến thể `night` và `glare` (9 thay vì 11).
Hazard đặt được: static_car 4/10, ped_dart 7/10, debris 7/10.

**Biến thể debris là vật cản thấp.** Vật được chèn là một tấm carton dẹt (`static.prop.creasedbox01`, 0,91 × 1,03 × 0,06 m) nằm trong làn. Đây là loại rác đường thường gặp và là ca khó cho cảm biến: camera thấy rõ, còn LiDAR 32 tia chỉ ghi được 0–6 điểm trên vật ở cả 7 scene. Biến thể này vì vậy cho thấy giới hạn của detector chỉ dùng LiDAR với vật thấp, và là lý do cần kết hợp camera với LiDAR. Tấm carton cán qua được, nên nằm ngoài định nghĩa `movable_object.debris` của nuScenes (vật quá lớn để cán qua an toàn); nhãn vẫn giữ lớp debris để tiện so sánh. Lớp này không nằm trong 10 lớp detector được chấm, nên không ảnh hưởng mAP. Bước tiếp theo: đổi sang vật cản có khối (thùng carton đứng, túi rác), kiểm tra tên blueprint trong CARLA 1.0, rồi render lại lượt nhãn debris của 7 scene (khoảng 30 phút GPU).

Ba scene 0553, 0757, 1100 không đặt được template nào. Lý do: xe ego gần như đứng yên trong khoảng được thử (t_hit ≥ 4 s), mà `hazards.select` bỏ qua mọi t_hit có tốc độ ego dưới 4 m/s (static) hoặc 3 m/s (ped). Xe đứng yên thì không có hướng va chạm, nên TTC không có nghĩa. Đây là hành vi đúng.
- **0553** (*wait at intersection*): v max 0.0 m/s.
- **1100** (*peds cross crosswalk*): v max 0.7 m/s.
- **0757** (*arrive at busy intersection*): ego chạy 5 m/s rồi giảm dần, 3.46 m/s lúc 4.0 s và 3.10 m/s lúc 4.5 s.
  - static: không có t_hit nào đủ 4 m/s.
  - ped: có 2 t_hit đủ tốc độ, nhưng cả hai bị loại ở bước kiểm tra làn đường hoặc va chạm với box có nhãn. Code không ghi lại bước nào loại.

Ô hazard ghi `t_hit`, TTC lúc camera thấy lần đầu, hoặc "không đặt được".

**scene-0061 (đã xong):**
- Lượt nhãn góc lệch `yaw10_up30`: 4600 → 3809, ghost 0.172.
- Mọi vật bị bỏ đều có lý do `no_pixels_no_points`. Chưa có camera entry nào bị lọc vì `occluded` mà làm mất cả vật.
- Retention theo category: car, truck, bus, bicycle, motorcycle, barrier, construction worker giữ 100%. Người đi bộ 48/55, cọc giao thông 62/71 (số còn lại bị lọc). Không có blueprint: `vehicle.construction` (2), `movable_object.debris` (1), `movable_object.pushable_pullable` (1).
- `static_car` **không đặt được** ở scene này, trong khi batch đầu đặt được tại 4.0 s. ⏳ Cần xem lý do (đổi chọn blueprint ở `d18fe9c` làm box xe khác, hay điều kiện làn / xuyên box).

### Nhận xét

⏳ Viết sau khi có số của cả 10 scene. Những điểm cần xem:

1. Ghost rate theo scene, và ghost đến từ đâu (vật ở xa ngoài tầm LiDAR, hay vật bị nhà của Town 10 che).
2. Số scene đặt được từng template nguy hiểm, và TTC lúc camera thấy lần đầu so với khoảng 1–3 s của PLAN.md.
3. Mask không nhãn còn lại sau bản sửa (scene-0061 là 0.0).
4. Survival theo camera ở biến thể `yaw10_up30` so với rig gốc.

### So với output của Phase 5 trong PLAN.md

| Yêu cầu | Kết quả |
| --- | --- |
| Thời tiết: mưa, sương, đêm, chói nắng | Có, 5 kiểu (kể cả clear). Glare đã xem bằng mắt: chói đúng phía trước ego0 |
| Góc nhìn / rig | Có, một offset (`yaw10_up30`) |
| Tình huống nguy hiểm theo template mục 6 | Có `static` (xe, vật rơi) và `ped`. **Chưa có** template cắt đầu xe |
| Tách lượt render (nhãn một lần, thời tiết chỉ RGB) | Có |
| Nhãn mỗi frame theo label spec | Có |
| Lọc tự động, `occlusion_filter` | Có |
| `manifest.json`: số biến thể, nhãn trước / sau lọc, lý do loại | Có |

## Chưa làm

- Template **cắt đầu xe** (mục 6 PLAN.md).
- Proxy asset cho category không có blueprint (từ Phase 4). Hiện các vật này bị bỏ và ghi vào `dropped`.
- Kiểm tra hazard xuyên nhà / vật tĩnh của map.
- Biến thể trên `map_mode: osm`: batch dùng `town` vì map OSM chỉ có mặt đường, ảnh không dùng được cho nhóm B.
- Seed / quét tham số hazard (khoảng cách, tốc độ người): mỗi scene hiện chỉ có một vị trí cho mỗi template.
- Chưa kiểm tra lại số tag semantic 12–19 trên CARLA 1.0 (shortcut trong `export.py`).

## Việc tiếp theo

1. ~~Chờ batch xong, chạy `export.py manifest`, điền các ô ⏳.~~ Xong 10/12. 0553, 0757, 1100 không đặt được hazard vì ego gần như đứng yên (xem bảng trên).
2. Xem một vài ảnh mưa / sương / đêm (glare đã xem). Motion blur: **giữ nguyên**. Lý do: `enable_postprocess_effects=False` tắt luôn exposure, tone mapping và bóng đổ, làm ảnh hỏng (PLAN.md phần 2, mục 2.3).
3. Tìm lý do `static_car` không đặt được ở scene-0061.
4. Thay `out_phase5/` ở máy local bằng `out/p5v2`.
5. Phase 6: scorecard, model 3D trên frame thật và frame dựng lại, robustness curve theo thời tiết.
