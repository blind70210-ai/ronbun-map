"""設定ファイルを読み、マップ(研究テーマ)ごとの設定に分ける。古い1マップ形式の設定もそのまま読める。"""
import copy
import re

LEGACY_NOTE_TAG = "論文マップ:自動"

BUILTIN = {
    "accept_tag": "採用",
    "reject_tag": "不採用",
    "show_candidates": True,
    "collect": {"max_new_candidates_per_run": 15, "max_pending_candidates": 20, "min_score": 5, "weight_cited_by_accepted": 3,
                "weight_keyword": 2, "max_keyword_bonus": 6, "keywords": []},
    "relate": {"gemini_model": "gemini-flash-latest", "batch_size": 8, "max_requests_per_run": 15,
               "seconds_between_requests": 13},
}


def _from_legacy(cfg):
    """以前の形式(zotero/collect/relate/map を1つずつ持つ)を、マップ1つの新形式に直す。"""
    z, c, m = cfg.get("zotero", {}), cfg.get("collect", {}), cfg.get("map", {})
    return {
        "defaults": {
            "accept_tag": z.get("accept_tag", "採用"), "reject_tag": z.get("reject_tag", "不採用"),
            "show_candidates": m.get("show_candidates", True),
            "collect": {k: v for k, v in c.items() if k != "keywords"},
            "relate": cfg.get("relate", {}),
        },
        "projects": [{
            "id": "main", "title": m.get("title", "論文マップ"),
            "seed_collection": z.get("seed_collection"), "inbox_collection": z.get("inbox_collection"),
            "keywords": c.get("keywords", []),
        }],
    }


ROOT_COLLECTION = "論文マップ"   # Zoteroでこのコレクションの中に作ったサブコレクションが、それぞれ1つのマップになる
INBOX_NAME = "受信箱"            # Zoteroで作ったマップの受信箱(マップのコレクションの中に自動で作る)


def defaults_of(cfg):
    if "projects" not in cfg:
        cfg = _from_legacy(cfg)
    return cfg.get("defaults") or {}


def _build(d, p, pid, zotero_extra=None):
    collect = {**BUILTIN["collect"], **(d.get("collect") or {}), **(p.get("collect") or {})}
    collect["keywords"] = p.get("keywords", collect.get("keywords", []))
    z = {
        "seed_collection": p["seed_collection"],
        "inbox_collection": p["inbox_collection"],
        "accept_tag": p.get("accept_tag", d.get("accept_tag", BUILTIN["accept_tag"])),
        "reject_tag": p.get("reject_tag", d.get("reject_tag", BUILTIN["reject_tag"])),
        "note_tag": p.get("note_tag") or (LEGACY_NOTE_TAG if pid == "main" else f"{LEGACY_NOTE_TAG}:{pid}"),
    }
    z.update(zotero_extra or {})
    return {
        "id": pid,
        "zotero": z,
        "collect": collect,
        "relate": {**BUILTIN["relate"], **(d.get("relate") or {}), **(p.get("relate") or {})},
        "map": {"title": p.get("title") or pid,
                "show_candidates": p.get("show_candidates", d.get("show_candidates", True))},
    }


def discover_projects(zotero, cfg, known):
    """Zoteroの「論文マップ」コレクションの中のサブコレクションを、それぞれ1つのマップとして読む。
    config.yaml にすでに書いてあるコレクションは除く。マップのidはZoteroのコレクションのキーから作る。"""
    d = defaults_of(cfg)
    root_name = d.get("map_root_collection", ROOT_COLLECTION)
    cols = zotero.collections_full()
    roots = [c["key"] for c in cols if c["name"] == root_name and not c["parent"]]
    if not roots:
        return []
    known_seeds = {p["zotero"]["seed_collection"] for p in known}
    out = []
    for c in sorted(cols, key=lambda c: c["name"]):
        if c["parent"] not in roots or c["name"] in known_seeds:
            continue
        pid = "z" + c["key"].lower()
        out.append(copy.deepcopy(_build(d, {"seed_collection": c["name"], "inbox_collection": INBOX_NAME,
                                            "title": c["name"]}, pid,
                                        {"seed_key": c["key"], "inbox_inside_seed": True})))
    return out


def load_projects(cfg):
    """マップごとに、処理で使う形の設定(zotero/collect/relate/map)を作って返す。"""
    if "projects" not in cfg:
        cfg = _from_legacy(cfg)
    d = cfg.get("defaults") or {}
    out, seen_ids, seen_inbox = [], set(), set()
    for p in cfg.get("projects") or []:
        pid = str(p.get("id", "")).strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", pid):
            raise SystemExit(f"config.yaml: id「{pid}」は半角英数字・-・_ で書いてください。")
        if pid in seen_ids:
            raise SystemExit(f"config.yaml: id「{pid}」が2回使われています。")
        for key in ("seed_collection", "inbox_collection"):
            if not p.get(key):
                raise SystemExit(f"config.yaml: マップ「{pid}」に {key} がありません。")
        if p["inbox_collection"] in seen_inbox:
            raise SystemExit(f"config.yaml: 受信箱「{p['inbox_collection']}」が複数のマップで使われています。"
                             "マップごとに別の名前にしてください。")
        seen_ids.add(pid)
        seen_inbox.add(p["inbox_collection"])
        out.append(_build(d, p, pid))
    return copy.deepcopy(out)
