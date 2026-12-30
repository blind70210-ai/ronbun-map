"""偽APIで2回分の実行(候補の追加 → 採否 → 関係の判定 → 書き戻し → 地図)を確かめる。"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import yaml  # noqa: E402

from ronbun_map.mapgen import build_graph, write_map, write_report  # noqa: E402
from ronbun_map.pipeline import Pipeline  # noqa: E402
from ronbun_map.store import Store  # noqa: E402
from tests.fakes import FakeGemini, FakeOpenAlex, FakeS2, FakeZotero, W  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def world():
    works = [
        W("W1", "Supporting pre-service teachers' lesson planning with design principles", 2019,
          "10.1000/a", refs=["W10", "W11", "W12", "W2"], authors=["Aiko Sato"],
          abstract="We examine lesson planning support for pre-service teachers."),
        W("W2", "教育実習生の指導案作成における事前協議の効果", 2021, "10.1000/b",
          refs=["W10", "W13"], authors=["Kenji Tanaka"], abstract="指導案 作成前の事前協議を分析した。"),
        W("W10", "Lesson study as a model for teacher learning", 2006, "10.1000/x10",
          refs=["W20"], authors=["Catherine Lewis"], cited=900, abstract="lesson study in Japan"),
        W("W11", "Instructional design checklist for novice teachers", 2015, "10.1000/x11",
          authors=["Mark Jones"], cited=40),
        W("W12", "Neural networks for protein folding", 2020, "10.1000/x12", authors=["P Q"], cited=5),
        W("W13", "Mentoring conversations in teacher education", 2018, "10.1000/x13",
          authors=["Ann Lee"], cited=120),
        W("W20", "Japanese lesson study origins", 1999, "10.1000/x20", authors=["Makoto Yoshida"], cited=300),
    ]
    s2 = {
        "10.1000/a": [
            {"paper": {"title": "Lesson study as a model for teacher learning", "doi": "10.1000/x10", "year": 2006},
             "contexts": ["We adopt the framework of lesson study (Lewis, 2006)."],
             "intents": ["methodology"], "influential": True},
            {"paper": {"title": "教育実習生の指導案作成における事前協議の効果", "doi": "10.1000/b", "year": 2021},
             "contexts": ["This study extends Tanaka (2021) by adding design principles."],
             "intents": ["background"], "influential": False},
        ],
    }
    return FakeOpenAlex(works), FakeS2(s2)


def test_two_runs():
    with open(os.path.join(ROOT, "config.yaml"), encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    seed = cfg["zotero"]["seed_collection"]
    z = FakeZotero()
    k1 = z.add(seed, title="Supporting pre-service teachers' lesson planning with design principles",
               DOI="10.1000/a", date="2019")
    k2 = z.add(seed, title="教育実習生の指導案作成における事前協議の効果", date="2021年3月")  # DOIなし
    k3 = z.add(seed, title="授業設計の事前支援に関する研究", date="2023")  # どのDBにもない
    oa, s2 = world()
    tmp = tempfile.mkdtemp()
    store = Store(os.path.join(tmp, "graph.json"))

    # --- 1回目 ---
    r1 = Pipeline(cfg, store, z, oa, s2, gemini=None, log=lambda *a: None).run()
    titles = [t.split("(")[0] for t in r1["new_candidates"]]
    assert "Lesson study as a model for teacher learning" in titles
    assert "Mentoring conversations in teacher education" in titles
    assert not any("protein" in t for t in titles), "関係の薄い論文は候補にしない"
    assert "授業設計の事前支援に関する研究" in r1["no_refs"]
    # 種どうし(W1→W2)の関係は、AIなしでも引用意図で仮に分類される
    b_id = store.find({"zotero_key": k2})
    e12 = store.edges[f"doi:10.1000/a > {b_id}"]
    assert e12["label"] == "background" and e12["label_source"] == "s2_intent"
    store.save()

    # --- 人の判断: W10を採用、W11を不採用、W13はそのまま ---
    inbox = z.cols[cfg["zotero"]["inbox_collection"]]
    for it in z.collection_items(inbox):
        if it["data"]["title"].startswith("Lesson study as"):
            it["data"]["tags"].append({"tag": "採用"})
        if it["data"]["title"].startswith("Instructional design"):
            it["data"]["tags"].append({"tag": "不採用"})

    # --- 2回目 ---
    store = Store(os.path.join(tmp, "graph.json"))
    gem = FakeGemini()
    r2 = Pipeline(cfg, store, z, oa, s2, gemini=gem, log=lambda *a: None).run()
    st = {p["title"]: p["status"] for p in store.papers.values()}
    assert st["Lesson study as a model for teacher learning"] == "accepted"
    assert st["Instructional design checklist for novice teachers"] == "rejected"
    assert st["Mentoring conversations in teacher education"] == "candidate"
    # 採用した論文の参考文献(W20)もたどれている
    assert any(e["target"] == "doi:10.1000/x20" for e in store.edges.values())
    # 種・採用どうしの関係はAIで判定済み
    e_method = store.edges["doi:10.1000/a > doi:10.1000/x10"]
    assert e_method["label"] == "uses_method" and e_method["label_source"] == "gemini"
    assert store.edges[f"doi:10.1000/a > {store.find({'zotero_key': k2})}"]["label"] == "extends"
    assert r2["judged"] >= 3 and gem.calls >= 1
    # Zoteroへの書き戻し: 関連アイテムとノート
    rel = z.items[k1]["data"]["relations"]["dc:relation"]
    assert z.item_uri(k2) in rel
    note = z.notes_of(k1)[0]
    assert "方法・枠組みの借用" in note and "拡張・発展" in note
    # 同じ内容なら3回目は書き換えない
    before = len(z.items)
    Pipeline(cfg, store, z, oa, s2, gemini=gem, log=lambda *a: None).run()
    assert len(z.items) == before or all(
        i["data"].get("itemType") != "note" for k, i in list(z.items.items())[before:]
    )
    assert k3 in [p.get("zotero_key") for p in store.papers.values()]

    # --- 地図とレポート ---
    nodes, edges = build_graph(store)
    assert {n["status"] for n in nodes} == {"seed", "accepted", "candidate"}
    out = os.path.join(tmp, "docs")
    write_map(store, out, "テスト用の論文マップ")
    html = open(os.path.join(out, "index.html"), encoding="utf-8").read()
    assert "__DATA__" not in html and "テスト用の論文マップ" in html
    json.load(open(os.path.join(out, "graph.json"), encoding="utf-8"))
    write_report(r2, os.path.join(tmp, "report.md"), store)
    return store, tmp


if __name__ == "__main__":
    store, tmp = test_two_runs()
    print("OK", tmp, len(store.papers), "papers", len(store.edges), "edges")
