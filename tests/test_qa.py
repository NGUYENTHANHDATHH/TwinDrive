import csv
from types import SimpleNamespace

import qa


def test_stratified_takes_the_same_count_per_kind():
    pool = [("scene-1", k, k, t) for k in ("a-clear", "a-rain") for t in range(40)] + \
           [("scene-1", "b-clear", "b-clear", t) for t in range(5)]
    pick = qa.stratified(pool, 0.1, seed=0)  # ceil(0.1 * 85 / 3) = 3 per kind
    assert sorted(p[1] for p in pick) == ["a-clear"] * 3 + ["a-rain"] * 3 + ["b-clear"] * 3
    assert pick == qa.stratified(pool, 0.1, seed=0)


def test_kappa():
    assert qa.kappa([1, 0, 1, 0], [1, 0, 1, 0]) == 1.0
    assert qa.kappa([1, 1, 0, 0], [1, 0, 1, 0]) == 0.0


def test_score_pass_rate_and_agreement(tmp_path):
    (tmp_path / "qa").mkdir()
    cols = ["id", "variant", "reviewer"] + [c for c, _ in qa.CHECKS]

    def write(name, rows):
        with open(tmp_path / "qa" / name, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=cols, restval="")
            w.writeheader()
            w.writerows(rows)
        return str(tmp_path / "qa" / name)

    a = write("a.csv", [{"id": "000", "variant": "v", "reviewer": "A"},
                        {"id": "001", "variant": "v", "reviewer": "A", "box_off": "1"},
                        {"id": "002", "variant": "v", "reviewer": ""}])  # not reviewed yet
    b = write("b.csv", [{"id": "001", "variant": "v", "reviewer": "B", "floating": "x"}])
    qa.score(SimpleNamespace(out=str(tmp_path), csv=a, second=b))
    import json
    res = json.load(open(tmp_path / "qa" / "qa_score.json"))
    assert res["frames"] == 2 and res["pass_rate"] == 0.5 and res["errors"]["box_off"] == 1
    assert res["agreement"]["frames"] == 1 and res["agreement"]["pass_agree"] == 1.0
    assert res["agreement"]["per_check_agree"]["box_off"] == 0.0


def test_split_then_merge(tmp_path):
    import json
    qadir = tmp_path / "qa"
    (qadir / "sheets").mkdir(parents=True)
    (qadir / "README.md").write_text("guide", encoding="utf-8")
    cols = ["id", "variant", "image", "review2", "reviewer"] + [c for c, _ in qa.CHECKS]
    rows = [{"id": f"{i:03d}", "variant": "v", "image": f"sheets/{i:03d}.jpg", "review2": str(int(i % 3 == 0)),
             "reviewer": ""} for i in range(10)]
    for r in rows:
        (qadir / r["image"]).write_bytes(b"x")
    qa.write_rows(qadir / "checklist.csv", rows, cols)
    a = SimpleNamespace(out=str(tmp_path), names="A,B,C,D", split=None)
    qa.split(a)
    ids = {"chinh": [], "lan2": []}
    for name in "ABCD":
        d = qadir / "split" / name
        own = {r["id"] for r in qa.read_rows(d / f"chinh_{name}.csv")}
        assert not own & {r["id"] for r in qa.read_rows(d / f"lan2_{name}.csv")}  # nobody double-checks themself
        for prefix in ids:
            path = d / f"{prefix}_{name}.csv"
            got = qa.read_rows(path)
            assert all((d / r["image"]).exists() for r in got)
            ids[prefix] += [r["id"] for r in got]
            qa.write_rows(path, [{**r, "id": str(int(r["id"])), "reviewer": name, "extra": "note"} for r in got],
                          cols + ["extra"])  # as Excel saves, with a note typed past the last column
    assert sorted(ids["chinh"]) == [r["id"] for r in rows]
    assert sorted(ids["lan2"]) == ["000", "003", "006", "009"]
    try:
        qa.split(a)
        raise AssertionError("split must not overwrite filled reviews")
    except SystemExit:
        pass
    qa.merge(a)
    res = json.load(open(qadir / "qa_score.json"))
    assert res["frames"] == 10 and res["agreement"]["frames"] == 4
