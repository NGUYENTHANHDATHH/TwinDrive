<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="public/logo+back.png">
  <img src="public/logo%2bback.png" alt="Logo TwinDrive: một ô tô thật và bản sao số của nó" width="420">
</picture>
<!-- 
<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="public/name-dark.png">
    <img src="public/name.png" alt="TwinDrive" width="440">
  </picture>
</h1> -->

**Tạo bản sao số của cảnh lái xe thật, cho bản sao đi qua nhiều điều kiện, và đo xem bản sao giống bản gốc đến đâu.**

[![Web demo](https://img.shields.io/badge/Web_demo-xem_ngay-00C853)](https://twindrive.github.io/TwinDrive/)
[![Python](https://img.shields.io/badge/Python-3.10--3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![CARLA](https://img.shields.io/badge/CARLA-1.0-0B1F38)](https://carla.org)
[![Dataset](https://img.shields.io/badge/Dataset-nuScenes_mini-5B5B5B)](https://www.nuscenes.org)
[![Detector](https://img.shields.io/badge/Detector-PointPillars-EE4C2C)](https://github.com/open-mmlab/mmdetection3d)

[Web demo](https://twindrive.github.io/TwinDrive/) ·
[Tổng quan](#-tổng-quan) ·
[Kết quả](#-kết-quả) ·
[Bắt đầu nhanh](#-bắt-đầu-nhanh) ·
[Tài liệu](#-tài-liệu)

</div>

---

## 🎯 Tổng quan

TwinDrive lấy một cảnh lái xe thật đã có nhãn 3D (nuScenes: camera, LiDAR, radar), dựng lại cảnh đó trong CARLA, rồi sinh ra nhiều biến thể có nhãn tự động: thời tiết khác, góc camera khác, có chèn tình huống nguy hiểm. Mỗi bộ dữ liệu sinh ra đi kèm các số đo cho biết nó đúng đến đâu, mất bao nhiêu nhãn và có dùng được để kiểm thử model hay không.

**Vì sao tên là TwinDrive:** _Twin_ là bản sao số (digital twin), mỗi cảnh thật có một "người anh em sinh đôi" trong mô phỏng. _Drive_ là cảnh lái xe, phục vụ đội perception / ADAS.

### Tính năng chính

- 🔁 **Real → Sim:** chuyển quỹ đạo, vật thể và hướng từ nuScenes sang CARLA.
- 📷 **Bộ cảm biến như xe thật:** 6 camera, 1 LiDAR, 5 radar theo thông số hiệu chuẩn của nuScenes, có thể thay bằng rig khác.
- 🌧️ **Biến thể có kiểm soát:** trời quang, mưa, sương, đêm, chói nắng; đổi góc camera.
- ⚠️ **Chèn tình huống nguy hiểm:** ô tô chết máy, vật rơi trên đường, người lao ra từ sau xe tải, kèm TTC.
- 🏷️ **Nhãn tự động:** box 3D, mask 2D, số điểm LiDAR / radar, lọc vật bị che.
- 📏 **Đo độ tin cậy:** so sim với thật bằng hình học, cảm biến, kết quả detector và QA thủ công.

### Giải quyết vấn đề gì

| Khó khăn của đội perception / ADAS              | TwinDrive làm gì                            |
| ----------------------------------------------- | ------------------------------------------- |
| Tình huống nguy hiểm hiếm, không quay thật được | Chèn tình huống vào cảnh thật, nhãn tự sinh |
| Gán nhãn 3D đắt                                 | Một cảnh có nhãn → nhiều biến thể có nhãn   |
| Thiếu dữ liệu mưa, sương, đêm                   | Cùng cảnh, đổi thời tiết                    |
| Đổi bộ cảm biến là dữ liệu cũ vô dụng           | Render lại cảnh cũ theo rig mới             |
| Không biết dữ liệu sim có đáng tin không        | Đo trên cùng keyframe với dữ liệu thật      |

## 🧩 Kiến trúc

```mermaid
flowchart LR
    A[nuScenes<br/>camera · LiDAR · radar · nhãn 3D] --> B[convert.py<br/>Real → Sim]
    B --> C[replay.py<br/>phát lại trong CARLA]
    H[hazards.py<br/>tình huống nguy hiểm] --> C
    V[variants.yaml<br/>thời tiết · góc nhìn] --> E[export.py<br/>chạy batch, gán nhãn]
    E --> C
    C --> D[rig.py<br/>camera · LiDAR · radar]
    D --> F[(Dataset có nhãn)]
    F --> G[detect.py + evaluate.py<br/>mAP sim so với thật]
    F --> Q[qa.py<br/>QA thủ công]
    F --> W[web_export.py<br/>web demo]
```

## 📊 Dữ liệu

**Đầu vào:** 10 cảnh của [nuScenes v1.0-mini](https://www.nuscenes.org) (Boston và Singapore, có cả ban đêm).

**Đầu ra:** 104 biến thể, 2.020 frame có nhãn.

| Biến thể              | Nội dung                    | Thời tiết                    |
| --------------------- | --------------------------- | ---------------------------- |
| `nuscenes-none`       | Phát lại nguyên cảnh        | quang, mưa, sương, đêm, chói |
| `yaw10_up30-none`     | Camera xoay 10°, nâng 30 cm | quang                        |
| `nuscenes-static_car` | Ô tô đứng yên trong làn     | quang, mưa                   |
| `nuscenes-debris`     | Thùng carton rơi trong làn  | quang                        |
| `nuscenes-ped_dart`   | Người lao ra từ sau xe tải  | quang, mưa                   |

Cảnh ban đêm không có biến thể `night` và `glare`. Không phải cảnh nào cũng có chỗ đặt tình huống nguy hiểm: `debris` và `ped_dart` đặt được ở 7/10 cảnh, `static_car` ở 4/10.

```
out/p5v2/<scene>/<rig>-<hazard>-<weather>/
├── sensors/t<giây>/    # ảnh camera, LiDAR, radar
├── labels.json         # nhãn (biến thể thời tiết trỏ về nhãn gốc)
├── rig.json            # thông số cảm biến
└── summary.json        # số đo của lượt chạy
```

Định nghĩa nhãn: [docs/label_spec.md](docs/label_spec.md).

## 📈 Kết quả

Chạy trên CARLA 1.0, map Town10, 10 cảnh.

### Dựng lại cảnh

| Số đo (trung vị 10 cảnh)                  | Giá trị |
| ----------------------------------------- | ------- |
| Quỹ đạo xe thu dữ liệu nằm trên làn đường | 99%     |
| BEV IoU của ô tô so với nhãn thật         | 0,93    |
| Xe trong cảnh nằm trên làn xe chạy        | 57%     |

### Detector trên sim so với thật

PointPillars train sẵn trên nuScenes, chạy trên LiDAR của cùng 404 keyframe:

| Lớp          |   AP thật |    AP sim |
| ------------ | --------: | --------: |
| car          |     0,738 |     0,705 |
| pedestrian   |     0,603 |     0,707 |
| barrier      |     0,571 |     0,054 |
| bus          |     0,401 |     0,158 |
| traffic_cone |     0,367 |     0,160 |
| truck        |     0,329 |     0,237 |
| motorcycle   |     0,180 |     0,097 |
| bicycle      |     0,082 |     0,000 |
| **mAP**      | **0,409** | **0,265** |

- **Ô tô và người đi bộ** cho kết quả sim gần với thật.
- **Asset CARLA lệch kích thước** đi cùng các lớp bị tụt mạnh (barrier, bus, cone).
- **Bản đồ không khớp** giải thích khoảng 1/3 khoảng chênh: chỉ giữ các frame có tối đa 25% xe nằm ngoài đường thì chênh lệch mAP giảm từ 0,144 xuống 0,098.
- **Độ bền với nhiễu LiDAR** ([Robo3D](https://arxiv.org/abs/2303.17597)): sim xếp hạng các loại nhiễu giống dữ liệu thật (Spearman 0,99), nhưng đánh giá thấp mức sụt giảm khi mất tia LiDAR.

### QA thủ công

4 người chấm 220 frame: 34% frame không có lỗi nào. Lỗi gặp nhiều nhất là vật trông vô lý (91 frame, ví dụ xe trên vỉa hè), tiếp theo là nhãn giữ lại cho vật không nhìn thấy (56 frame). Trên 44 frame được hai người chấm, độ đồng thuận rất thấp (Cohen's kappa −0,24), nên tỷ lệ đạt này mới chỉ mang tính tham khảo.

## 📋 Yêu cầu

| Việc                      | Cần gì                                                                        |
| ------------------------- | ----------------------------------------------------------------------------- |
| Chạy unit test            | Python 3.10–3.12, không cần GPU                                               |
| Dựng cảnh trong CARLA 1.0 | Linux, GPU NVIDIA từ 16 GB VRAM                                               |
| Chạy detector             | Venv riêng với mmdet3d ([scripts/setup_mmdet3d.sh](scripts/setup_mmdet3d.sh)) |
| Dữ liệu                   | nuScenes v1.0-mini (khoảng 5 GB)                                              |

## 🚀 Bắt đầu nhanh

### Cài đặt

```bash
git clone https://github.com/twindrive/TwinDrive.git
cd TwinDrive

python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt

python -m pytest tests -q       # không cần CARLA
```

Để chạy với server, cài thêm client đi kèm bản tải CARLA 1.0 (chọn file `cp3xx` đúng với phiên bản Python của bạn):

```bash
pip install <thư-mục-CARLA>/PythonAPI/carla/dist/carla-1.0-cp311-cp311-linux_x86_64.whl
```

Hướng dẫn đầy đủ: [SET_UP_CARLA1.md](SET_UP_CARLA1.md).

### Phát lại một cảnh

Cần server CARLA đang chạy.

```bash
python replay.py --dataroot /path/to/nuscenes --scene scene-0061 \
    --catalog blueprints_carla1.json --rig nuscenes --out out/replay
```

### Sinh toàn bộ biến thể

```bash
python export.py run --dataroot /path/to/nuscenes --variants variants.yaml --out out/p5v2
python export.py manifest --dataroot /path/to/nuscenes --out out/p5v2
```

### Đánh giá bằng detector

```bash
/workspace/venv_mmdet3d/bin/python detect.py --dataroot /path/to/nuscenes --out out/p5v2 \
    --config /workspace/checkpoints/pointpillars_hv_fpn_sbn-all_8xb4-2x_nus-3d.py \
    --checkpoint /workspace/checkpoints/hv_pointpillars_fpn_sbn-all_4x8_2x_nus-3d_20210826_104936-fca299c1.pth

python evaluate.py --dataroot /path/to/nuscenes --out out/p5v2
```

### QA thủ công

```bash
python qa.py sample --out out/p5v2                      # tạo ảnh cần chấm
python qa.py split  --out out/p5v2 --names A,B,C,D      # chia cho từng người
python qa.py merge  --out out/p5v2                      # gộp kết quả, tính điểm
```

## 📁 Cấu trúc dự án

```
TwinDrive/
├── convert.py          # nuScenes → tọa độ và actor CARLA
├── replay.py           # phát lại cảnh, đo sai số, chọn vị trí trên map
├── rig.py              # camera, LiDAR, radar
├── hazards.py          # mẫu tình huống nguy hiểm
├── export.py           # chạy batch biến thể, ghi nhãn
├── variants.yaml       # cấu hình thời tiết, rig, tình huống
├── detect.py           # chạy PointPillars
├── evaluate.py         # mAP sim so với thật
├── robo3d_c.py         # nhiễu LiDAR để đo độ bền
├── asset_sizes.py      # so kích thước asset CARLA với nhãn thật
├── map_check.py        # kiểm tra xe có nằm trên đường
├── anchor_search.py    # thử các map và vị trí đặt cảnh
├── qa.py               # bộ công cụ QA thủ công
├── web_export.py       # xuất dữ liệu cho web demo
├── web/                # mã nguồn web demo
├── scripts/            # cài đặt Pod, CARLA, mmdet3d
├── tests/              # unit test
└── docs/               # đặc tả nhãn
```

## 📚 Tài liệu

| Tài liệu                                                                                                              | Nội dung                                  |
| --------------------------------------------------------------------------------------------------------------------- | ----------------------------------------- |
| [PLAN.md](PLAN.md)                                                                                                    | Kế hoạch, bộ metric, hướng xử lý giới hạn |
| [PHASE_1](PHASE_1.md) · [PHASE_2](PHASE_2.md) · [PHASE_3](PHASE_3.md) · [PHASE_4](PHASE_4.md) · [PHASE_5](PHASE_5.md) | Ghi chú kỹ thuật từng giai đoạn           |
| [SET_UP_CARLA1.md](SET_UP_CARLA1.md)                                                                                  | Cài CARLA 1.0 trên Pod Runpod             |

## 🚧 Giới hạn

- Đường và nhà cửa là của map CARLA, không phải nơi quay thật, nên có frame xe nằm trên vỉa hè hoặc xuyên vào vật tĩnh.
- Xe thu dữ liệu đi theo quỹ đạo đã ghi, không phản ứng với tình huống nguy hiểm: dùng để kiểm thử perception, chưa dùng cho planning.
- Detector chỉ đọc LiDAR, trong khi thời tiết CARLA chỉ thay đổi ảnh camera.
- Ảnh CARLA vẫn khác ảnh thật về hình thức.
- nuScenes chỉ cho phép dùng phi thương mại; dữ liệu sinh ra từ nó chịu cùng điều khoản.

## 🤝 Đóng góp

1. Tạo nhánh mới từ `main`.
2. Thay đổi code, thêm test tương ứng.
3. Chạy `python -m pytest tests -q`.
4. Mở pull request.

## 🙏 Tham khảo

- [nuScenes: A multimodal dataset for autonomous driving](https://arxiv.org/abs/1903.11027)
- [CARLA: An Open Urban Driving Simulator](https://arxiv.org/abs/1711.03938)
- [PointPillars: Fast Encoders for Object Detection from Point Clouds](https://arxiv.org/abs/1812.05784)
- [Robo3D: Towards Robust and Reliable 3D Perception against Corruptions](https://arxiv.org/abs/2303.17597)
