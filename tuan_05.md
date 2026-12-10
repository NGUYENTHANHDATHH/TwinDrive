# Báo cáo tuần 5: TwinDrive (đến 10/12/2026)

**Tóm tắt:**
- Pipeline đã chạy hết trên CARLA 1.0: 10 scene nuScenes mini, 104 biến thể, 2020 frame có nhãn, không lượt nào lỗi.
- PointPillars đạt mAP 0.409 trên LiDAR thật và 0.265 trên LiDAR sim, cùng 404 keyframe.
- Đã đo được hai nguyên nhân của khoảng chênh 0.144 (asset CARLA lệch kích thước, bản đồ đặt xe ra ngoài đường) và kiểm tra độ bền bằng nhiễu Robo3D.
- Còn lại trước hạn 14/12: QA thủ công và hoàn thiện báo cáo.

Báo cáo đang viết: [Báo cáo TwinDrive](https://claude.ai/artifact/UAUbXRgKPgX1uC9UdpGZmb). Chi tiết kỹ thuật: [PLAN_v2.md](PLAN_v2.md), [PHASE_5.md](PHASE_5.md).

## Việc đã làm trong tuần

| Việc | Kết quả | File |
|---|---|---|
| Chuyển sang CARLA 1.0 (UE5), replay đủ 10 scene | Ego trên làn 99%, BEV IoU ô tô 0.93 (trung vị 10 scene) | [PHASE_3.md](PHASE_3.md) |
| Thử đường thật từ OpenStreetMap | Chỉ có mặt đường, ảnh không dùng được; batch giữ Town10 | [PHASE_4.md](PHASE_4.md) |
| Batch biến thể: 5 thời tiết, 1 góc nhìn, 3 tình huống nguy hiểm | 104/104 biến thể, 50 lượt nhãn, 2020 frame | [PHASE_5.md](PHASE_5.md) |
| Detector trên sim và real (nhóm E) | mAP real 0.409, sim 0.265 | `detect.py`, `evaluate.py` |
| Độ bền với 4 loại nhiễu LiDAR của Robo3D, 3 mức | Sim xếp hạng nhiễu giống real (Spearman 0.99) | `robo3d_c.py` |
| Bảng kích thước asset so với nhãn nuScenes | Các lớp tụt mAP đều có asset lệch | `asset_sizes.py` |
| Kiểm tra bản đồ: xe nằm trên loại làn nào | 40% box xe nằm ngoài đường trên Town10 | `map_check.py` |
| Thử đặt scene trên Town12 và Town15 | Town12 giảm gap trên 3 scene; Town15 không tốt hơn | `anchor_search.py`, `replay.py --map` |
| Bộ QA: 220 sheet, chia việc và gộp kết quả | Sẵn sàng cho nhóm chấm | `qa.py sample / split / merge / score` |

## Kết quả chính

**Detector, 10 scene, 404 keyframe:**

| Lớp | AP real | AP sim |
|---|---|---|
| car | 0.738 | 0.705 |
| pedestrian | 0.603 | 0.707 |
| barrier | 0.571 | 0.054 |
| bus | 0.401 | 0.158 |
| traffic_cone | 0.367 | 0.160 |
| truck | 0.329 | 0.237 |
| motorcycle | 0.180 | 0.097 |
| bicycle | 0.082 | 0.000 |
| **mAP** | **0.409** | **0.265** |

**Vì sao sim thấp hơn real:**
- **Asset:** car và pedestrian lệch kích thước từ 0.1 m trở xuống, và AP sim bằng hoặc cao hơn real. Các lớp tụt đều có asset lệch: barrier chỉ có 1 mẫu và ngắn hơn 42%, bus ngắn hơn 2.9 m, cone cao hơn 55%.
- **Bản đồ:** chỉ giữ các frame có ≤ 25% xe ngoài đường thì gap giảm từ 0.144 xuống 0.098. Như vậy bản đồ giải thích khoảng 1/3 gap.
- **Đổi sang Town12** trên 3 scene có nhiều xe trên đường hơn: gap giảm từ 0.114 xuống 0.071 (không tính cone, vì cone chỉ có ở 1 scene nên AP rất nhiễu).

**Độ bền với nhiễu (Robo3D):**
- Với fog và motion blur, sim khớp real: mỗi ô lệch không quá 0.08.
- Với nhiễu làm mất tia LiDAR, sim giữ mAP cao hơn real 0.06–0.17.
- Kết luận: dùng sim để xếp hạng độ bền theo loại nhiễu được, nhưng sim ước lượng thấp mức sụt khi mất tia.

## Vấn đề gặp và cách xử lý

| Vấn đề | Cách xử lý |
|---|---|
| Thời tiết CARLA chỉ đổi ảnh, còn detector chỉ đọc LiDAR | Đo độ bền bằng nhiễu Robo3D áp lên LiDAR |
| Code cross_sensor của Robo3D cho kết quả khác nhau giữa real và sim, vì hai bên lưu điểm LiDAR theo thứ tự khác nhau | Chọn ring trực tiếp; kết quả khớp code gốc trên real |
| Town10 còn khoảng 150 xe là mesh tĩnh, thành vật không có nhãn | Ẩn chúng khi replay; ở scene 0061, số mask không nhãn giảm từ 19.6 về 0 mỗi frame; cả 10 scene giờ đều là 0 |
| Trên Town12, đường dốc làm camera chui xuống dưới mặt đường | Thêm `follow_road`: nâng ego và các vật theo cao độ đường |
| Chỉ số gộp chọn Town15 cho scene 0757 nhưng render ra kém hơn Town10 | Chọn town theo tỉ lệ xe trên đường, không theo chỉ số gộp |
| Motion blur của UE5 làm nhòe xe | Giữ nguyên, vì tắt hậu kỳ làm mất cả bóng và phơi sáng; ghi vào phần QA |

## Kế hoạch đến 14/12

| Ngày | Việc |
|---|---|
| 11–12/12 | Cả nhóm chấm QA 220 sheet, rồi chạy `qa.py merge` để có tỉ lệ đạt và kappa |
| 11–13/12 | Hoàn thiện báo cáo, điền phần QA |
| 13/12 | Rà lại số liệu với file json, nộp |

Không làm trước hạn, sẽ ghi vào phần hướng phát triển: lưu 10 sweep LiDAR, tình huống cắt đầu xe, chạy lại toàn bộ batch với bản đồ chọn riêng cho từng scene, thêm detector camera.

## Cần mentor góp ý

1. **Dataset gốc:** ảnh và LiDAR của 104 biến thể (ước khoảng 15 GB) hiện chỉ nằm trên pod. Đề bài có yêu cầu nộp kèm không? Nếu không, nhóm sẽ terminate pod để thôi tốn chi phí.
2. **Kết quả Town12:** chỉ có 3 scene. Nên đưa vào phần kết quả, hay chỉ để ở phần hướng phát triển?
3. **Báo cáo:** có mẫu định dạng hay giới hạn độ dài không?
