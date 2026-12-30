"""⑤ マッピング: 操作できる地図(docs/index.html)と、他のアプリ用のデータ(docs/graph.json)を作る。"""
import json
import os

from .gemini import LABELS
from .store import ACTIVE, STATUS_JA

TEMPLATE = os.path.join(os.path.dirname(__file__), "map_template.html")


def short_label(p):
    first = (p.get("authors") or [""])[0].split(" ")[-1] if p.get("authors") else ""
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
                "contexts": e.get("contexts", []),
            })
    return nodes, edges


def write_map(store, out_dir, title, show_candidates=True):
    nodes, edges = build_graph(store, show_candidates)
    data = {"title": title, "updated": (store.meta.get("updated_at") or store.meta.get("last_run") or "")[:10],
            "nodes": nodes, "edges": edges, "status_names": STATUS_JA}
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "graph.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    with open(TEMPLATE, encoding="utf-8") as f:
        html = f.read()
    html = html.replace("__TITLE__", title.replace("<", "&lt;")).replace("__DATA__", payload)
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    # GitHub PagesでJekyllの変換をさせない
    open(os.path.join(out_dir, ".nojekyll"), "w").close()
    return len(nodes), len(edges)


def write_report(report, path, store):
    def section(title, rows):
        body = "\n".join(f"- {r}" for r in rows) if rows else "- (なし)"
        return f"## {title}\n\n{body}\n"
    parts = [f"# 実行レポート({store.meta.get('last_run', '')})\n",
             section("Zoteroに追加した新しい候補", report["new_candidates"]),
             section("今回「採用」になった論文", report["accepted"]),
             section("今回「不採用」になった論文", report["rejected"]),
             section("参考文献を取得できなかった論文(日本語論文に多い)", report["no_refs"]),
             f"## 関係の判定\n\n- AIで判定した件数:{report['judged']}\n"
             + (f"- {report['relate_note']}\n" if report["relate_note"] else ""),
             section("エラー", report["errors"])]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
