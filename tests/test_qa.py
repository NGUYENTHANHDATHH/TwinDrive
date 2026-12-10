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
