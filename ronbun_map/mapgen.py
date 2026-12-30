"""⑤ マッピング: 操作できる地図(docs/index.html)と、他のアプリ用のデータ(docs/graph.json)を作る。"""
import html
import json
import os

from .gemini import LABELS
from .store import ACTIVE, STATUS_JA

TEMPLATE = os.path.join(os.path.dirname(__file__), "map_template.html")


def family_name(name):
    """筆頭著者の姓。日本語などは先頭、英語などは末尾の語。"""
    parts = (name or "").replace(",", " ").split()
    if not parts:
        return ""
    return parts[0] if any(ord(ch) >= 0x2E80 for ch in name) else parts[-1]


def short_label(p):
    first = family_name((p.get("authors") or [""])[0])
    t, width, cut = p.get("title") or "", 0, ""
    for ch in t:  # 日本語は英字の2倍の幅として数え、2行に収める
        width += 1 if ord(ch) < 0x2E80 else 2
        if width > 30:
            cut += "…"
            break
        cut += ch
    t = cut
    return f"{first} {p.get('year') or ''}\n{t}".strip()


def build_graph(store, show_candidates=True):
    keep = set(ACTIVE) | ({"candidate"} if show_candidates else set())
    nodes, ids = [], set()
    for pid, p in sorted(store.papers.items()):
        if p.get("status") not in keep:
            continue
        ids.add(pid)
        nodes.append({
            "id": pid, "title": p.get("title"), "short": short_label(p), "year": p.get("year"),
            "authors": p.get("authors", []), "venue": p.get("venue"), "status": p["status"],
            "doi": p.get("doi"), "zotero_key": p.get("zotero_key"), "abstract": p.get("abstract"),
            "score": p.get("score"), "why": p.get("why"),
        })
    edges = []
    for eid, e in sorted(store.edges.items()):
        if e["source"] in ids and e["target"] in ids:
            edges.append({
                "id": eid, "source": e["source"], "target": e["target"],
                "label": e.get("label"), "label_ja": LABELS.get(e.get("label") or "", "関係未判定"),
                "label_source": e.get("label_source"), "reason": e.get("reason"),
                "evidence": e.get("evidence"), "confidence": e.get("confidence"),
                "contexts": e.get("contexts", []), "hidden": bool(e.get("hidden")),
            })
    return nodes, edges


def write_map(store, out_dir, title, show_candidates=True, map_id="main", maps=None):
    """1つのマップを out_dir/index.html と out_dir/graph.json に書く。maps は切り替え用の一覧。"""
    nodes, edges = build_graph(store, show_candidates)
    data = {"id": map_id, "title": title, "maps": maps or [], "seed_key": store.meta.get("seed_key"),
            "updated": (store.meta.get("updated_at") or store.meta.get("last_run") or "")[:10],
            "nodes": nodes, "edges": edges, "status_names": STATUS_JA}
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "graph.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    with open(TEMPLATE, encoding="utf-8") as f:
        page = f.read()
    page = page.replace("__TITLE__", html.escape(title)).replace("__DATA__", payload)
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    return len(nodes), len(edges)


PORTAL = """<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>論文マップ一覧</title>{redirect}
<style>
 body{{margin:0;font-family:"Hiragino Sans","Noto Sans JP","Yu Gothic UI",sans-serif;color:#1f2328;background:#f6f8fa}}
 main{{max-width:760px;margin:0 auto;padding:28px 16px}}
 h1{{font-size:22px;margin:0 0 18px}}
 a.card{{display:block;background:#fff;border:1px solid #d8dee4;border-radius:10px;padding:16px 18px;margin-bottom:12px;
   color:inherit;text-decoration:none}}
 a.card:hover{{border-color:#0b5cad}}
 .t{{font-size:17px;font-weight:bold;color:#0b5cad}} .s{{font-size:13px;color:#656d76;margin-top:4px}}
</style></head><body><main>
<h1>論文マップ一覧</h1>
{cards}
</main></body></html>
"""


def write_portal(docs_dir, maps):
    """docs/index.html にマップの一覧を書く。マップが1つだけなら、そのマップへ自動で移動する。"""
    cards = "\n".join(
        f'<a class="card" href="{html.escape(m["id"])}/"><div class="t">{html.escape(m["title"])}</div>'
        f'<div class="s">種・採用 {m["active"]} 本 / 候補 {m["candidates"]} 本 / 関係 {m["edges"]} 本'
        f' / 更新 {html.escape(m["updated"])}</div></a>' for m in maps)
    redirect = (f'<meta http-equiv="refresh" content="0; url={html.escape(maps[0]["id"])}/">'
                if len(maps) == 1 else "")
    with open(os.path.join(docs_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(PORTAL.format(cards=cards, redirect=redirect))
    # GitHub PagesでJekyllの変換をさせない
    open(os.path.join(docs_dir, ".nojekyll"), "w").close()


def write_report(report, path, store):
    def section(title, rows):
        body = "\n".join(f"- {r}" for r in rows) if rows else "- (なし)"
        return f"## {title}\n\n{body}\n"
    parts = [f"# 実行レポート({store.meta.get('last_run', '')})\n",
             section("Zoteroに追加した新しい候補",
                     report["new_candidates"] or ([report["pending_note"]] if report.get("pending_note") else [])),
             section("今回「採用」になった論文", report["accepted"]),
             section("今回「不採用」になった論文", report["rejected"]),
             section("参考文献を取得できなかった論文(日本語論文に多い)", report["no_refs"]),
             f"## 関係の判定\n\n- AIで判定した件数:{report['judged']}\n"
             + (f"- {report['relate_note']}\n" if report["relate_note"] else ""),
             section("エラー", report["errors"])]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
