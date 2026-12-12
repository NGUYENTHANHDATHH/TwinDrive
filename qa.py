"""QA kit (PLAN.md Phase 6 step 3): a stratified sample of labeled frames as review sheets, a checklist CSV for the
reviewers, then the QA pass rate and the agreement between two reviewers from the filled CSVs.

  python qa.py sample --out out/p5v2 [--rate 0.05] [--seed 0]
      -> <out>/qa/sheets/<id>.jpg, <out>/qa/checklist.csv, <out>/qa/README.md (reviewer guide)
  python qa.py score --out out/p5v2 --csv <out>/qa/checklist_A.csv [--second <out>/qa/checklist_B.csv]
      -> <out>/qa/qa_score.json
  python qa.py split --out out/p5v2 [--names A,B,C,D]
      -> <out>/qa/split/<name>/ (own sheets + chinh_<name>.csv, lan2_<name>.csv), one folder to send to each reviewer
  python qa.py merge --out out/p5v2 [--split qa]
      -> <out>/qa/primary.csv, <out>/qa/second.csv from the filled files in split/, then the score

Sample: every frame of every finished variant (weather passes included: their images differ, their labels are the
label pass's), stratified by variant kind (rig x hazard x weather): the same count from each kind, scenes mixed.
`review2` marks 20 % of the sample for the second reviewer. A sheet is the 6 cameras of one frame, each label drawn:
kept labels as a tinted mask + the 3D box projected (front face thick), filtered camera entries as a thin red 2D
box with the reason. Ghost labels (no pixel, no LiDAR point) have nothing to draw; the header counts them.
"""
import argparse
import csv
import functools
import json
import math
import os
import random
import shutil

import numpy as np

import convert as cv
import export
import rig

CHECKS = [  # column, what a 1 means (README.md)
    ("box_off", "Box 3D lệch khỏi vật (quá khoảng 1/4 kích thước), sai kích cỡ rõ rệt, hoặc sai hướng (mặt trước vẽ đậm)"),
    ("missing", "Có xe / người / xe đạp nhìn rõ trong ảnh mà không có nhãn (không tô màu)"),
    ("wrong_class", "Sai lớp, ví dụ xe tải ghi là car, người ghi là xe"),
    ("floating", "Vật lơ lửng trên mặt đường hoặc lún xuống đường"),
    ("penetration", "Hai vật xuyên vào nhau, hoặc vật xuyên vào nhà / cây / cột"),
    ("implausible", "Vật trông vô lý: đứng giữa nhà, xe nằm trên vỉa hè không hợp lý, mẫu xe sai hẳn loại"),
    ("not_visible", "Nhãn được giữ (có tô màu) nhưng vật thực ra không nhìn thấy: bị che hết, chìm trong sương / bóng tối"),
    ("weather", "Ảnh không đúng thời tiết của tên biến thể: rain không thấy mưa, fog không thấy sương, glare không chói"),
    ("hazard", "Tình huống nguy hiểm vô lý: vật cản không nằm trong làn xe mình, người không bước ra từ sau xe tải"),
]
LAYOUT = ("CAM_FRONT_LEFT", "CAM_FRONT", "CAM_FRONT_RIGHT", "CAM_BACK_LEFT", "CAM_BACK", "CAM_BACK_RIGHT")
TILE = (800, 450)
EDGES = [(i, j) for i in range(8) for j in range(i + 1, 8) if bin(i ^ j).count("1") == 1]  # rig.box_corners order
COLORS = {"vehicle": (0, 200, 0), "human": (255, 160, 0), "hazard": (255, 0, 255), "other": (0, 215, 255)}  # BGR


@functools.lru_cache(maxsize=4)
def label_frames(out, scene, variant):
    with open(os.path.join(out, scene, variant, "labels.json")) as f:
        lab = json.load(f)
    if "labels_from" in lab:
        return lab["labels_from"], label_frames(out, scene, lab["labels_from"])[1]
    return variant, {fr["t"]: fr for fr in lab["frames"]}


def build_pool(out):
    """[(scene, variant, label pass, t)] of every finished variant."""
    pool = []
    for scene in sorted(s for s in os.listdir(out) if s.startswith("scene-")):
        for v in sorted(os.listdir(os.path.join(out, scene))):
            d = os.path.join(out, scene, v)
            if os.path.exists(os.path.join(d, "summary.json")) and os.path.exists(os.path.join(d, "labels.json")):
                src, frames = label_frames(out, scene, v)
                pool += [(scene, v, src, t) for t in sorted(frames)]
    return pool


def stratified(pool, rate, seed):
    """Same count from each variant kind, at least 1; sorted so the ids follow scene and time."""
    rng = random.Random(seed)
    kinds = sorted({p[1] for p in pool})
    per = max(1, math.ceil(rate * len(pool) / len(kinds)))
    pick = []
    for k in kinds:
        group = [p for p in pool if p[1] == k]
        pick += rng.sample(group, min(per, len(group)))
    return sorted(pick)


def color(o):
    if o["hazard"]:
        return COLORS["hazard"]
    return COLORS.get(o["category"].split(".")[0], COLORS["other"])


def draw_camera(cv2, img, cam, frame):
    W, H = cam["width"], cam["height"]
    M = rig.transform_matrix(cam["location"], cam["rotation"])  # camera in the CARLA ego frame
    tint = img.copy()
    lines = []
    for o in frame["objects"]:
        e = o["cameras"].get(cam["name"])
        if not e:
            continue
        if not e["kept"]:
            x0, y0, x1, y1 = map(int, e["bbox"])
            lines.append(("rect", (x0, y0, x1, y1), (0, 0, 255), 1, e["reason"]))
            continue
        c = color(o)
        if e["rle"]:
            tint[export.rle_decode(e["rle"])] = c
        b = o["box"]
        uv, d = rig.project_carla(rig.box_corners(b["center"], b["rotation"], b["size"]) @ cv.S, M, W, H, cam["fov"])
        text = o["category"].split(".")[-1] + (f" HAZARD {o['hazard']}" if o["hazard"] else "") + \
            (f" ttc {o['ttc_s']}" if o["ttc_s"] is not None else "")
        if (d > 0.1).all():
            lines.append(("box", uv, c, 3, text))
        else:
            x0, y0, x1, y1 = map(int, e["bbox"])
            lines.append(("rect", (x0, y0, x1, y1), c, 3, text))
    img = cv2.addWeighted(tint, 0.35, img, 0.65, 0)
    for kind, g, c, w, text in lines:
        if kind == "box":
            p = g.astype(int)
            for i, j in EDGES:
                cv2.line(img, tuple(p[i]), tuple(p[j]), c, w + 2 if i >= 4 and j >= 4 else w)  # i, j >= 4: front face
            org = p.min(0)
        else:
            cv2.rectangle(img, g[:2], g[2:], c, w)
            org = g[:2]
        cv2.putText(img, text, (int(org[0]), max(int(org[1]) - 6, 20)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, c, 2)
    img = cv2.resize(img, TILE)
    cv2.putText(img, cam["name"], (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    return img


def sheet(out, scene, variant, src, t, sid):
    import cv2
    frame = label_frames(out, scene, variant)[1][t]
    with open(os.path.join(out, scene, src, "rig.json")) as f:
        cams = {c["name"]: c for c in json.load(f)["cameras"]}
    d = os.path.join(out, scene, variant, "sensors", f"t{t:07.3f}")
    tiles = [draw_camera(cv2, cv2.imread(os.path.join(d, n + ".jpg")), cams[n], frame) for n in LAYOUT]
    grid = np.vstack([np.hstack(tiles[:3]), np.hstack(tiles[3:])])
    objs = frame["objects"]
    head = np.zeros((50, grid.shape[1], 3), np.uint8)
    cv2.putText(head, f"#{sid}  {scene}  {variant}  t={t:.2f} s  |  labels kept {sum(o['kept'] for o in objs)}, "
                      f"ghost {sum(not o['kept'] for o in objs)}  |  green vehicle, blue human, magenta hazard, "
                      f"yellow other, red = filtered", (10, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
    return np.vstack([head, grid]), sum(o["kept"] for o in objs)


def sample(a):
    import cv2
    qa = os.path.join(a.out, "qa")
    os.makedirs(os.path.join(qa, "sheets"), exist_ok=True)
    pick = stratified(build_pool(a.out), a.rate, a.seed)
    second = set(random.Random(a.seed + 1).sample(range(len(pick)), max(1, round(0.2 * len(pick)))))
    rows = []
    for i, (scene, v, src, t) in enumerate(pick):
        sid = f"{i:03d}"
        img, kept = sheet(a.out, scene, v, src, t, sid)
        cv2.imwrite(os.path.join(qa, "sheets", sid + ".jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        rows.append({"id": sid, "scene": scene, "variant": v, "t": t, "image": f"sheets/{sid}.jpg", "labels_kept": kept,
                     "review2": int(i in second), "reviewer": "", **{c: "" for c, _ in CHECKS}, "note": ""})
        print(f"{sid} {scene} {v} t={t}", flush=True)
    with open(os.path.join(qa, "checklist.csv"), "w", newline="", encoding="utf-8-sig") as f:  # BOM: Excel reads UTF-8
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(qa, "README.md"), "w", encoding="utf-8") as f:
        f.write(readme(len(rows), len(second)))
    print(f"{len(rows)} sheets ({len(second)} for the second reviewer) in {qa}")


def readme(n, n2):
    checks = "\n".join(f"| `{c}` | {d} |" for c, d in CHECKS)
    return f"""# Hướng dẫn kiểm tra nhãn (QA)

## Bạn đang làm gì?

Chúng ta phát lại cảnh giao thông thật trong phần mềm mô phỏng CARLA để tạo ảnh kèm **nhãn** (khung hộp đánh dấu xe, người, vật cản). Máy tự gắn nhãn nên có thể sai. Việc của bạn là **nhìn ảnh và đánh dấu loại lỗi nào xuất hiện**. Bạn không cần sửa ảnh hay sửa nhãn.

Cả nhóm có {n} ảnh, trong đó {n2} ảnh được người thứ hai chấm lại để xem hai người có chấm giống nhau không.

## Các bước

1. Giải nén thư mục được gửi. Ảnh nằm trong `sheets/`.
2. Mở file CSV được giao bằng Excel hoặc Google Sheets. Mỗi dòng là một ảnh.
3. Mở ảnh có tên ghi ở cột `image` (ví dụ `sheets/007.jpg`). **Phóng to** để xem từng camera.
4. Ghi tên bạn vào cột `reviewer`. **Dòng không có tên sẽ không được tính**, kể cả đã đánh dấu lỗi.
5. Xem lần lượt 9 cột lỗi. Lỗi nào xuất hiện **ít nhất một lần** trong ảnh (ở bất kỳ camera nào) thì ghi `1`. Không có thì để trống.
6. Ghi ngắn vào cột `note` camera nào, vật nào. Ví dụ: `CAM_FRONT: xe con nằm trên vỉa hè`.
7. Lưu file, giữ nguyên tên, định dạng **CSV UTF-8** (ngăn cách bằng dấu phẩy). Không xoá, thêm hay đổi thứ tự cột.

Không cần làm một lượt, có thể lưu lại rồi làm tiếp. Hãy **tự chấm**, không xem bài của người khác.

## Cách đọc một ảnh

Mỗi ảnh gồm 6 camera gắn quanh xe thu dữ liệu (gọi là "xe mình", không xuất hiện trong ảnh):

| | Trái | Giữa | Phải |
| --- | --- | --- | --- |
| Hàng trên (nhìn trước) | `CAM_FRONT_LEFT` | `CAM_FRONT` | `CAM_FRONT_RIGHT` |
| Hàng dưới (nhìn sau) | `CAM_BACK_LEFT` | `CAM_BACK` | `CAM_BACK_RIGHT` |

Dòng chữ trên cùng: số ảnh, tên cảnh, **tên biến thể**, thời điểm, số nhãn được giữ (`labels kept`) và số nhãn không vẽ được (`ghost`, bỏ qua).

| Trên ảnh | Nghĩa |
| --- | --- |
| Hộp **xanh lá** | Xe (ô tô, xe tải, xe máy, xe đạp) |
| Hộp **xanh dương** | Người |
| Hộp **tím** (chữ `HAZARD`) | Vật nguy hiểm được cố ý chèn vào. `ttc` là số giây trước khi xe mình chạm tới |
| Hộp **vàng** | Vật khác: cọc tiêu, rào chắn |
| Cạnh hộp vẽ **đậm hơn** | Mặt trước của vật, dùng để xem hướng |
| Khung **đỏ mảnh** (`too_small`, `occluded`) | Máy cố ý bỏ nhãn vì vật quá nhỏ hoặc bị che. **Không phải lỗi** |

## Tên biến thể

Tên có dạng `góc camera - tình huống - thời tiết`, ví dụ `nuscenes-ped_dart-rain`.

| Phần | Giá trị | Bạn phải thấy |
| --- | --- | --- |
| Góc camera | `nuscenes` | Bình thường |
| | `yaw10_up30` | Camera xoay 10 độ và cao hơn 30 cm, không phải lỗi |
| Tình huống | `none` | Không chèn gì |
| | `static_car` | Một ô tô đứng yên chắn trong làn xe mình |
| | `debris` | Một thùng carton nằm trong làn xe mình |
| | `ped_dart` | Một người lao ra đường từ sau xe tải |
| Thời tiết | `clear` | Trời quang |
| | `rain` | Mưa, đường ướt |
| | `fog` | Sương mù |
| | `night` | Ban đêm |
| | `glare` | Mặt trời thấp, chói thẳng phía trước |

Vật nguy hiểm không phải lúc nào cũng lọt vào ảnh (chưa xuất hiện hoặc đã đi qua). Không thấy hộp tím thì không tính là lỗi.

## 9 cột lỗi

| Cột | Ghi 1 khi |
| --- | --- |
{checks}

## Trường hợp hay gặp

| Bạn thấy | Ghi `1` vào |
| --- | --- |
| Ô tô chạy hoặc đỗ trên vỉa hè | `implausible` |
| Camera bị tường che gần hết, hoặc nhìn xuyên vào trong nhà | `implausible`, ghi note `xe mình trong tường` |
| Xe cắm một phần vào tường, cây, cột hoặc xe khác | `penetration` |
| Hộp đúng chỗ nhưng bánh xe hoặc chân người không chạm đất | `floating` |
| Có người hoặc xe nhìn rõ mà không có hộp nào, kể cả khung đỏ | `missing` |
| Hộp vẽ vào bức tường vì vật nằm hẳn phía sau | `not_visible` |

**Không** tính là lỗi: khung đỏ; vật rất nhỏ ở xa; nhà cửa, đường phố không giống ngoài đời; hình dáng xe, người hơi giả vì là đồ hoạ.

Một ảnh có thể có nhiều lỗi, đánh dấu tất cả. Ảnh không có lỗi nào thì chỉ cần ghi tên. Không chắc thì ghi `1` và giải thích ở `note`.
"""


def person_readme(name, guide):
    return (f"# Phần việc của {name}\n\n"
            f"1. `chinh_{name}.csv`: phần chấm chính.\n"
            f"2. `lan2_{name}.csv`: chấm lại một số ảnh của người khác, cách làm giống hệt.\n\n"
            "Chấm xong cả hai thì gửi lại **đúng hai file CSV này**.\n\n" + guide)


def read_review(path):
    """{id: {"variant", "pass", check: bool}} of the rows with a reviewer."""
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            if not r.get("reviewer", "").strip():
                continue
            flags = {c: r.get(c, "").strip().lower() in ("1", "x") for c, _ in CHECKS}
            out[r["id"]] = {"variant": r["variant"], "pass": not any(flags.values()), **flags}
    return out


def kappa(a, b):
    """Cohen's kappa of two equal-length boolean lists."""
    a, b = np.asarray(a, bool), np.asarray(b, bool)
    po = float(np.mean(a == b))
    pe = a.mean() * b.mean() + (1 - a.mean()) * (1 - b.mean())
    return 1.0 if pe == 1 else round((po - pe) / (1 - pe), 3)


GROUPS = {"labels": ("box_off", "missing", "wrong_class", "floating"), "scene": ("implausible", "penetration")}


def wilson(k, n, z=1.96):
    """95 % Wilson interval of k successes in n."""
    p, d = k / n, 1 + z * z / n
    c, h = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(c - h, 3), round(c + h, 3)]


def score(a):
    r1 = read_review(a.csv)
    if not r1:
        raise SystemExit(f"no reviewed row in {a.csv} (fill the reviewer column)")
    by_kind = {}
    for v in sorted({r["variant"] for r in r1.values()}):
        rs = [r for r in r1.values() if r["variant"] == v]
        by_kind[v] = {"frames": len(rs), "pass_rate": round(np.mean([r["pass"] for r in rs]), 3)}
    gpass = lambda r, g: not any(r[c] for c in GROUPS[g])
    groups = {}
    for g in GROUPS:
        k = sum(gpass(r, g) for r in r1.values())
        groups[g] = {"checks": list(GROUPS[g]), "pass_rate": round(k / len(r1), 3), "ci95": wilson(k, len(r1))}
    k = sum(r["pass"] for r in r1.values())
    res = {"frames": len(r1), "pass_rate": round(float(np.mean([r["pass"] for r in r1.values()])), 3),
           "pass_ci95": wilson(k, len(r1)), "groups": groups,
           "errors": {c: sum(r[c] for r in r1.values()) for c, _ in CHECKS}, "by_variant": by_kind}
    if a.second:
        r2 = read_review(a.second)
        both = sorted(set(r1) & set(r2))
        if both:
            res["agreement"] = {"frames": len(both),
                                "pass_agree": round(float(np.mean([r1[i]["pass"] == r2[i]["pass"] for i in both])), 3),
                                "pass_kappa": kappa([r1[i]["pass"] for i in both], [r2[i]["pass"] for i in both]),
                                "group_kappa": {g: kappa([gpass(r1[i], g) for i in both], [gpass(r2[i], g) for i in both])
                                                for g in GROUPS},
                                "per_check_agree": {c: round(float(np.mean([r1[i][c] == r2[i][c] for i in both])), 3)
                                                    for c, _ in CHECKS}}
    with open(os.path.join(a.out, "qa", "qa_score.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1, ensure_ascii=False))


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if "reviewer" not in (reader.fieldnames or []):
            raise SystemExit(f"{path}: no 'reviewer' column (save as comma-separated CSV UTF-8)")
        return [{**r, "id": r["id"].zfill(3)} for r in reader]  # Excel turns 007 into 7


def write_rows(path, rows, fields):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")  # reviewers type into columns past the last
        w.writeheader()
        w.writerows(rows)


def split(a):
    """Row i is reviewed by person i % n; its second review (review2 = 1) goes to the next person."""
    names = [s.strip() for s in a.names.split(",") if s.strip()]
    if len(set(names)) != len(names) or len(names) < 2:
        raise SystemExit("--names needs at least 2 different names")
    qa = os.path.join(a.out, "qa")
    root = os.path.join(qa, "split")
    if os.path.exists(root):
        raise SystemExit(f"{root} already exists (it may hold filled reviews): move or delete it first")
    rows = read_rows(os.path.join(qa, "checklist.csv"))
    with open(os.path.join(qa, "README.md"), encoding="utf-8") as f:
        guide = f.read()
    n = len(names)
    for k, name in enumerate(names):
        first = rows[k::n]
        second = [r for i, r in enumerate(rows) if (i + 1) % n == k and r["review2"] == "1"]
        d = os.path.join(root, name)
        os.makedirs(os.path.join(d, "sheets"))
        for r in first + second:
            shutil.copy(os.path.join(qa, r["image"]), os.path.join(d, r["image"]))
        write_rows(os.path.join(d, f"chinh_{name}.csv"), first, list(rows[0]))
        write_rows(os.path.join(d, f"lan2_{name}.csv"), second, list(rows[0]))
        with open(os.path.join(d, "README.md"), "w", encoding="utf-8") as f:
            f.write(person_readme(name, guide))
        print(f"{name}: {len(first)} primary + {len(second)} second review -> {d}")


def merge(a):
    qa = os.path.join(a.out, "qa")
    root = a.split or os.path.join(qa, "split")
    fields = list(read_rows(os.path.join(qa, "checklist.csv"))[0])
    paths = []
    for prefix, out_name in (("chinh", "primary.csv"), ("lan2", "second.csv")):
        done, total = [], 0
        for name in sorted(os.listdir(root)):
            rows = read_rows(os.path.join(root, name, f"{prefix}_{name}.csv"))
            filled = [r for r in rows if r["reviewer"].strip()]
            print(f"{prefix}_{name}.csv: {len(filled)}/{len(rows)} reviewed")
            done, total = done + filled, total + len(rows)
        paths.append(os.path.join(qa, out_name))
        write_rows(paths[-1], sorted(done, key=lambda r: r["id"]), fields)
        print(f"{out_name}: {len(done)}/{total}")
    a.csv, a.second = paths
    score(a)


def main():
    ap = argparse.ArgumentParser(description="QA sample sheets and QA score.")
    ap.add_argument("cmd", choices=("sample", "score", "split", "merge"))
    ap.add_argument("--out", default="out/p5v2")
    ap.add_argument("--rate", type=float, default=0.05, help="share of all frames to review (PLAN.md: 5-10 %%)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--names", default="A,B,C,D", help="split: reviewer names, comma-separated")
    ap.add_argument("--split", help="merge: folder of <name>/chinh_<name>.csv, lan2_<name>.csv (default <out>/qa/split)")
    ap.add_argument("--csv", help="score: the first reviewer's filled checklist")
    ap.add_argument("--second", help="score: the second reviewer's checklist (agreement on the shared rows)")
    a = ap.parse_args()
    if a.cmd == "score" and not a.csv:
        ap.error("score needs --csv")
    {"sample": sample, "score": score, "split": split, "merge": merge}[a.cmd](a)


if __name__ == "__main__":
    main()
