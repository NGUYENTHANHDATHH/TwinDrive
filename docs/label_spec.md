# Label spec (Phase 5)

Bản nháp do engineer viết theo PLAN.md mục 10, ghi đúng những gì `export.py` đang làm. Annotator duyệt lại các ngưỡng; nếu đổi thì sửa hằng số trong `export.py` và chạy lại.

## 1. Định dạng

Mỗi lượt nhãn ghi `out/p5/<scene>/<rig>-<hazard>-<weather>/labels.json`. Các lượt chỉ có RGB (thời tiết khác) chỉ chứa `{"labels_from": "<lượt nhãn>"}`, vì actor, rig và nhãn giống hệt nhau.

Mỗi keyframe (2 Hz, cùng `sample_token` với nuScenes) có danh sách vật. Mỗi vật gồm:

| Trường | Ý nghĩa |
| --- | --- |
| `instance_token` | Token nuScenes. Vật chèn vào có dạng `hazard:static`, `hazard:walker`, `hazard:occluder` |
| `category`, `tier` | Category nuScenes; bậc asset (mục 5 PLAN.md): 1 đúng loại, 2 gần loại |
| `hazard`, `ttc_s` | Vai trò của vật chèn và TTC = `t_hit − t` (ego chạy open-loop nên đúng theo cấu tạo) |
| `box` | Box của actor được render (kích thước blueprint), hệ ego tại `t`, quy ước nuScenes |
| `box_gt` | Cùng tâm, kích thước theo annotation nuScenes |
| `lidar_pts`, `radar_pts` | Số điểm CARLA trong `box` |
| `cameras.<CAM>` | `bbox` lấy từ mask, `mask_px`, `visibility`, `rle` (COCO uncompressed, column-major), `kept`, `reason` |

`unlabeled.<CAM>` liệt kê id các mask xe / người (semantic tag 12–19) không thuộc nhãn nào, dùng cho miss rate.

## 2. Ngưỡng

| Ngưỡng | Giá trị | Ghi chú |
| --- | --- | --- |
| Mask tối thiểu | 100 px (`MIN_MASK_PX`) | Nhỏ hơn → camera entry `too_small` |
| Visibility tối thiểu | 0.1 (`MIN_VISIBILITY`) | Chỉ áp khi `occlusion_filter` (pilot) → `occluded` |
| Dung sai depth | 0.3 m | Điểm trên mặt box được coi là nhìn thấy khi pixel thuộc chính vật đó, hoặc depth ảnh xa hơn điểm − 0.3 m |
| Giữ vật | ≥ 1 camera entry được giữ, hoặc ≥ 1 điểm LiDAR trong box | Nếu không → `no_pixels_no_points` (nhãn ma) |

Visibility = số điểm nhìn thấy / tổng số điểm lưới 5×5 trên 6 mặt box (150 điểm). Điểm nằm ngoài ảnh tính là không nhìn thấy, nên visibility gộp cả bị che lẫn bị cắt ở mép ảnh.

## 3. Lơ lửng / xuyên nhau

Như Phase 2: lệch dài / rộng do khác model không tính lỗi khi tâm đáy khớp. Penetration chỉ tính cặp xuyên nhau mới (không có trong annotation).

## 4. Proxy

Chưa làm (Phase 4, ngoài phạm vi hiện tại). Category không có blueprint bị bỏ và ghi vào `dropped` của `labels.json`.

## 5. Tình huống nguy hiểm hợp lệ

`hazards.select` chọn thời điểm `t_hit` đầu tiên (từ giây thứ 4, bước 0.5 s) thỏa mãn:

- Ego đang chạy: tối thiểu 4 m/s (vật cản) hoặc 3 m/s (người).
- Vật cản nằm trên làn Driving; xe che nằm trên làn Driving / Parking / Shoulder; người được phép đứng trên vỉa hè.
- Không box nào của hazard xuyên box annotation hoặc box ego (ego được xét đến 0.5 s trước `t_hit`) tại các keyframe.
- Người: TTC lúc bắt đầu bước ra = `lateral / speed` (mặc định 2.8 m / 1.5 m/s = 1.87 s), nằm trong khoảng 1–3 s của template.

Chưa kiểm tra xuyên nhà / vật tĩnh của map.

## 6. Giải mã sensor CARLA 1.0

- Depth (m): `1000 * (R + G*256 + B*65536) / (256**3 − 1)`, raw buffer thứ tự BGRA; file `_depth.png` lưu uint16 cm.
- Instance: kênh R = semantic tag, id = `G + 256 B`. Trên 1.0, id là `AActor::GetUniqueID()`, map sang `instance_token` qua `actors.json`.
