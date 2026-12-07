# TwinDrive

**Tạo bản sao số của cảnh lái xe thật, cho bản sao đi qua mọi điều kiện, và đo xem bản sao giống bản gốc đến đâu.**

TwinDrive lấy một cảnh lái xe thật đã có nhãn 3D (nuScenes: camera, LiDAR, radar), dựng lại cảnh đó trong CARLA, rồi sinh ra nhiều biến thể có nhãn tự động: thời tiết khác, góc nhìn khác, bộ cảm biến khác, có chèn tình huống nguy hiểm. Mỗi bộ dữ liệu sinh ra đều đi kèm một **scorecard** cho biết nó đúng đến đâu, mất bao nhiêu nhãn và có dùng được để kiểm thử model hay không.

## Vì sao tên là TwinDrive

Tên ghép từ **Twin** và **Drive**.

**Twin: bản sao số (digital twin).** Mỗi cảnh thật có một "người anh em sinh đôi" trong mô phỏng. Ý tưởng sinh đôi đi qua cả repo:

| "Twin" | Nghĩa là | Phần trong repo |
| --- | --- | --- |
| **Sinh ra bản sao** | Dịch tọa độ, vật thể và đường phố từ cảnh thật sang CARLA | `convert.py`, `replay.py`, `worldgen.py` |
| **Bản sao nhìn như xe thật** | Gắn camera, LiDAR, radar đúng vị trí như trên xe thật, hoặc theo bộ cảm biến của khách hàng | `rig.py` |
| **Bản sao trong điều kiện khác** | Cùng cảnh đó, nhưng trời mưa, sương, đêm, chói, hoặc nhìn từ góc khác | `variants.yaml`, `export.py` |
| **Bản sao gặp nguy hiểm** | Cùng cảnh đó, nhưng có vật cản, người lao ra, xe cắt đầu: điều không thể thử trên cảnh thật | `hazards.py` |
| **So hai anh em** | Đặt bản sao cạnh bản gốc, đo lệch bao nhiêu: vị trí, cảm biến, nhãn, kết quả model | `evaluate.py` → scorecard |

Bốn dòng đầu là những gì TwinDrive *tạo ra*. Dòng cuối là điều làm nó khác một công cụ sinh dữ liệu thông thường: một bản sao chỉ đáng tin khi đã đo được nó giống bản gốc đến đâu.

**Drive: lái xe, và thúc đẩy.** Dữ liệu là cảnh lái xe thật. Mục đích là giúp đội perception / ADAS kiểm thử và cải thiện model.

## Giải quyết vấn đề gì

| Pain point của đội perception / ADAS | TwinDrive làm gì |
| --- | --- |
| Tình huống nguy hiểm hiếm, không quay thật được | Chèn tình huống vào cảnh thật, nhãn tự sinh |
| Gán nhãn 3D đắt | Một cảnh có nhãn → N biến thể có nhãn |
| Thiếu dữ liệu mưa, sương, đêm | Cùng cảnh, đổi thời tiết, đo model tụt bao nhiêu |
| Đổi bộ cảm biến là dữ liệu cũ vô dụng | Render lại cảnh cũ theo rig mới |
| Không biết dữ liệu sim có đáng tin không | Scorecard 5 nhóm metric, có baseline để so |

## Scorecard: 5 câu hỏi cho mỗi bộ dữ liệu

| Nhóm | Câu hỏi | Ví dụ metric |
| --- | --- | --- |
| A. Hình học | Vật thể đặt có đúng chỗ không? | Sai số tâm / hướng, BEV IoU, vật lơ lửng / xuyên nhau, xe ra khỏi đường |
| B. Cảm biến | CARLA "nhìn" cảnh có giống xe thật không? | Số điểm LiDAR / radar trên mỗi vật so với dữ liệu thật, 2D IoU, FID |
| C. Nhãn | Có mất nhãn không? | Tỷ lệ vật giữ được theo category, nhãn ma, nhãn thiếu, tỷ lệ đạt QA |
| D. Đa dạng | Có đủ phong phú không? | Số biến thể / cảnh, độ phủ thời tiết × góc nhìn, số tình huống nguy hiểm |
| E. Hữu ích | Có dùng được không? | Khoảng cách kết quả model trên cảnh thật và cảnh sim; độ tụt của model theo thời tiết |

Chi tiết từng metric: [PLAN.md](PLAN.md#3-bộ-metrics-chấm-điểm-dataset-trọng-tâm).

## Pipeline

```mermaid
flowchart LR
    A[nuScenes<br/>camera · LiDAR · radar · nhãn 3D] --> B[convert.py<br/>Real → Sim]
    B --> C[replay.py<br/>phát lại + ground_snap]
    W[worldgen.py<br/>đường từ OSM<br/>vật thiếu → proxy] --> C
    C --> D[rig.py<br/>camera · LiDAR · radar]
    D --> E[export.py + hazards.py<br/>thời tiết × góc nhìn × nguy hiểm]
    E --> F[(Dataset có nhãn)]
    F --> G[evaluate.py<br/>Scorecard A–E]
    C -.-> G
    D -.-> G
```

## Trạng thái repo

| File | Vai trò | Trạng thái |
| --- | --- | --- |
| [`convert.py`](convert.py) | Real → Sim: tọa độ, hướng, chọn mẫu xe, ghi vật bị bỏ | ✅ xong, 10/10 unit test |
| [`dump_blueprints.py`](dump_blueprints.py) | Đo kích thước các mẫu xe CARLA → [`blueprints.json`](blueprints.json) | ✅ đã chạy trên CARLA 0.9.16 (9 nhóm) |
| [`smoke_test.py`](smoke_test.py) | Phase 0: xe + camera RGB / depth / semantic + LiDAR + radar, tự chấm pass/fail | ✅ 13/13 pass trên Pod |
| [`carla_view.py`](carla_view.py) | Xem CARLA trên trình duyệt khi server không có màn hình | ✅ |
| [`tests/`](tests/) | Unit test | ✅ 33 test (Phase 1–3) |
| [`replay.py`](replay.py) | Phát lại cảnh trong CARLA, đo sai số tại keyframe, ghi video | 🟨 Phase 2: anchor theo quỹ đạo vật thể, `ground_snap`, BEV IoU, penetration chạy được |
| [`refine.py`](refine.py) | Thử `refine_traj` (LiDAR/radar), kiểm tra bằng keyframe bị giấu | ⛔ Kém hơn lerp trên 10 scene mini, không dùng (xem PLAN.md Phase 2) |
| [`rig.py`](rig.py) | Đặt camera, LiDAR, radar đúng như xe thật hoặc theo rig khách; metric nhóm B | 🟨 Phase 3: chạy qua `replay.py --rig nuscenes`; `python rig.py --check` = test cột mốc |
| `worldgen.py` | Đường thật từ OpenStreetMap, ghép proxy cho vật CARLA không có | ⬜ Phase 4 |
| `variants.yaml`, `hazards.py`, `export.py` | Biến thể thời tiết / góc nhìn / nguy hiểm, xuất nhãn | ⬜ Phase 5 |
| `evaluate.py` | Gom metric thành scorecard | ⬜ Phase 2–6 |
| `config.yaml` | Cờ baseline vs pilot | ⬜ |

Tài liệu: [PLAN.md](PLAN.md) (kế hoạch đầy đủ) · [PHASE_1.md](PHASE_1.md) · [PHASE_2.md](PHASE_2.md) · [PHASE_3.md](PHASE_3.md) (ghi chú code từng phase) · [SET_UP.md](SET_UP.md) (dựng Pod Runpod mới) · [SET_UP_v2.md](SET_UP_v2.md) (vào Pod chung của team bằng VS Code).

## Chạy thử

```bash
python -m pytest tests -q        # Phase 1, không cần CARLA hay GPU
```

## Giới hạn

- Ảnh CARLA vẫn khác ảnh thật về hình thức; scorecard đo khoảng cách này chứ không xóa được nó.
- Map ở mức MVP chỉ có mặt đường thật (từ OSM), chưa có nhà cửa thật.
- Ego phát lại theo quỹ đạo thật, không phản ứng với nguy hiểm: đủ cho kiểm thử perception, chưa đủ cho kiểm thử planning.
- nuScenes chỉ cho phép dùng phi thương mại; dữ liệu sinh ra từ nó chịu cùng điều khoản.
