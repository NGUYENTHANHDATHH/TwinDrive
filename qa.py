"""QA kit (PLAN.md Phase 6 step 3): a stratified sample of labeled frames as review sheets, a checklist CSV for the
reviewers, then the QA pass rate and the agreement between two reviewers from the filled CSVs.

  python qa.py sample --out out/p5v2 [--rate 0.05] [--seed 0]
      -> <out>/qa/sheets/<id>.jpg, <out>/qa/checklist.csv, <out>/qa/README.md (reviewer guide)
  python qa.py score --out out/p5v2 --csv <out>/qa/checklist_A.csv [--second <out>/qa/checklist_B.csv]
      -> <out>/qa/qa_score.json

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

Có {n} khung hình cần kiểm tra, mỗi khung là một ảnh trong `sheets/`: 6 camera của xe, hàng trên nhìn phía trước, hàng dưới nhìn phía sau.

## Cách làm

1. Copy `checklist.csv` thành `checklist_<tên bạn>.csv` (mỗi người một file, không sửa file gốc).
2. Người kiểm tra 1 làm **tất cả** các dòng. Người kiểm tra 2 chỉ làm các dòng có `review2 = 1` ({n2} dòng) và **không xem** file của người 1.
3. Mỗi dòng: mở ảnh ở cột `image`, ghi tên vào cột `reviewer`. Với mỗi cột lỗi bên dưới, ghi `1` nếu lỗi đó xuất hiện **ít nhất một lần** trong khung hình, để trống hoặc ghi `0` nếu không có. Ghi chú ngắn vào `note` nếu cần (camera nào, vật nào).
4. Dòng nào có điền `reviewer` mới được tính, nên có thể làm dần.

## Ký hiệu trên ảnh

- **Tô màu + box 3D:** nhãn được giữ. Xanh lá: xe. Xanh dương: người. Tím: vật nguy hiểm được chèn vào (kèm TTC, số giây trước khi xe mình chạm tới). Vàng: vật khác (cọc, rào chắn).
- Mặt trước của box vẽ **đậm hơn**: dùng để xem hướng có đúng không.
- **Khung đỏ mảnh:** nhãn bị lọc ở camera này (`too_small`: quá nhỏ, `occluded`: bị che gần hết). Đây là chủ ý, **không** tính là lỗi `missing`.
- Dòng đầu ảnh ghi scene, biến thể (rig-hazard-thời tiết), thời điểm và số nhãn.

## Các cột lỗi

| Cột | Ghi 1 khi |
| --- | --- |
{checks}

Không chắc thì ghi `1` và giải thích ở `note`.
"""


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


def score(a):
    r1 = read_review(a.csv)
    if not r1:
        raise SystemExit(f"no reviewed row in {a.csv} (fill the reviewer column)")
    by_kind = {}
    for v in sorted({r["variant"] for r in r1.values()}):
        rs = [r for r in r1.values() if r["variant"] == v]
        by_kind[v] = {"frames": len(rs), "pass_rate": round(np.mean([r["pass"] for r in rs]), 3)}
    res = {"frames": len(r1), "pass_rate": round(float(np.mean([r["pass"] for r in r1.values()])), 3),
           "errors": {c: sum(r[c] for r in r1.values()) for c, _ in CHECKS}, "by_variant": by_kind}
    if a.second:
        r2 = read_review(a.second)
        both = sorted(set(r1) & set(r2))
        if both:
            res["agreement"] = {"frames": len(both),
                                "pass_agree": round(float(np.mean([r1[i]["pass"] == r2[i]["pass"] for i in both])), 3),
                                "pass_kappa": kappa([r1[i]["pass"] for i in both], [r2[i]["pass"] for i in both]),
                                "per_check_agree": {c: round(float(np.mean([r1[i][c] == r2[i][c] for i in both])), 3)
                                                    for c, _ in CHECKS}}
    with open(os.path.join(a.out, "qa", "qa_score.json"), "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res, indent=1, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description="QA sample sheets and QA score.")
    ap.add_argument("cmd", choices=("sample", "score"))
    ap.add_argument("--out", default="out/p5v2")
    ap.add_argument("--rate", type=float, default=0.05, help="share of all frames to review (PLAN.md: 5-10 %%)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--csv", help="score: the first reviewer's filled checklist")
    ap.add_argument("--second", help="score: the second reviewer's checklist (agreement on the shared rows)")
    a = ap.parse_args()
    if a.cmd == "score" and not a.csv:
        ap.error("score needs --csv")
    sample(a) if a.cmd == "sample" else score(a)


if __name__ == "__main__":
    main()
