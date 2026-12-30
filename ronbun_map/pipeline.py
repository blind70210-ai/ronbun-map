"""処理の本体: Zotero同期 → 集める(③) → 候補をZoteroへ → 紐づける(④) → 書き戻し(①) 。"""
import hashlib
import html
import math
import re

from .gemini import LABELS, label_from_intents
from .store import ACTIVE, now
from .zotero import item_doi, paper_to_zotero_item


def _year(date):
    m = re.search(r"(1[89]|20)\d\d", date or "")
    return int(m.group(0)) if m else None


KEYWORD_NOTE_TITLE = "キーワード"
CORRECTION_NOTE_TITLE = "関係の修正"   # 地図の編集モードで直した関係を、Zoteroのこのノートに1行ずつ記録する
CORRECTION_LINE = re.compile(r"^\[関係\]\s*(\S+)\s+->\s+(\S+)\s+=\s+([a-z_]+)\s*(?:\|\s*([^|]*))?")


def note_lines(note_html):
    text = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", "\n", note_html or "", flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return [x.strip() for x in text.splitlines() if x.strip()]


def parse_corrections(notes):
    """「関係の修正」ノートから {(引用する側, される側): (ラベル, メモ)} を読む。同じ組は後の行が優先。"""
    out = {}
    for note in notes:
        lines = note_lines(note)
        if not lines or not lines[0].startswith(CORRECTION_NOTE_TITLE):
            continue
        for line in lines[1:]:
            m = CORRECTION_LINE.match(line)
            if not m:
                continue
            key = (m.group(1), m.group(2))
            if m.group(3) == "auto":          # 「手動の設定をやめる」= その組の修正を取り消す
                out.pop(key, None)
            elif m.group(3) in LABELS or m.group(3) == "hidden":
                out[key] = (m.group(3), (m.group(4) or "").strip())
    return out


def note_keywords(zotero, seed_key):
    """マップのコレクションにある「キーワード」で始まる単独ノートの語(1行に1つ、または読点区切り)。なければ None。"""
    for note in zotero.collection_notes(seed_key):
        lines = note_lines(note)
        if lines and lines[0].startswith(KEYWORD_NOTE_TITLE):
            words = []
            for line in lines[1:]:
                words += [w.strip(" ・-") for w in re.split(r"[、,，/]", line)]
            return list(dict.fromkeys(w for w in words if w))[:30]
    return None


def tag_keywords(seed_items, zc):
    """種の論文に付いているタグ(このシステムのタグは除く)。"""
    skip = {zc.get("accept_tag"), zc.get("reject_tag")}
    tags = []
    for item in seed_items:
        for t in item["data"].get("tags", []):
            name = t.get("tag", "").strip()
            if name and name not in skip and not name.startswith("論文マップ"):
                tags.append(name)
    return list(dict.fromkeys(tags))[:30]


def zotero_keywords(zotero, seed_key, seed_items, zc):
    """Zoteroで作ったマップのキーワード: ノートがあればノート、なければタグ。"""
    words = note_keywords(zotero, seed_key)
    return words if words is not None else tag_keywords(seed_items, zc)


def _is_cjk(s):
    return any(ord(ch) >= 0x2E80 for ch in s or "")


def zotero_item_to_paper(item):
    d = item["data"]
    authors = []
    for c in d.get("creators", []):
        if c.get("name"):
            authors.append(c["name"])
        elif c.get("lastName"):
            last, first = c.get("lastName", ""), c.get("firstName", "")
            # 日本語などは「姓 名」、英語などは「名 姓」の順にそろえる
            authors.append(f"{last} {first}".strip() if _is_cjk(last) else f"{first} {last}".strip())
    return {
        "title": d.get("title"),
        "year": _year(d.get("date")),
        "authors": authors[:10],
        "doi": item_doi(d),
        "abstract": (d.get("abstractNote") or "")[:1500],
        "venue": d.get("publicationTitle") or d.get("bookTitle") or d.get("proceedingsTitle"),
        "zotero_key": item["key"],
    }


class Pipeline:
    def __init__(self, cfg, store, zotero=None, openalex=None, s2=None, gemini=None, log=print):
        self.cfg, self.store = cfg, store
        self.zotero, self.oa, self.s2, self.gemini = zotero, openalex, s2, gemini
        self.log = log
        self.dry_run = False
        self.note_tag = cfg["zotero"].get("note_tag", "論文マップ:自動")
        self.report = {"new_candidates": [], "accepted": [], "rejected": [], "no_refs": [],
                       "judged": 0, "relate_note": "", "errors": []}

    # ---------- ① Zoteroから種・採否を読む ----------
    def sync_zotero(self):
        zc = self.cfg["zotero"]
        seed_key = zc.get("seed_key") or self.zotero.find_collection(zc["seed_collection"])
        if not seed_key:
            raise SystemExit(f"Zoteroにコレクション「{zc['seed_collection']}」が見つかりません。"
                             f"config.yaml の seed_collection を確認してください。")
        # Zoteroで作ったマップは、受信箱をそのマップのコレクションの中に作る
        inbox_parent = seed_key if zc.get("inbox_inside_seed") else None
        if self.dry_run:
            self.inbox_key = self.zotero.find_collection(zc["inbox_collection"], inbox_parent)
        else:
            self.inbox_key = self.zotero.ensure_collection(zc["inbox_collection"], inbox_parent)
        self.seed_key = seed_key
        self.store.meta["seed_key"] = seed_key
        seen = set()
        seed_items = self.zotero.collection_items(seed_key)
        # キーワードはZoteroのノートで変えられる(config.yaml で決めたマップも、ノートがあればノートを優先)
        if zc.get("inbox_inside_seed"):
            self.cfg["collect"]["keywords"] = zotero_keywords(self.zotero, seed_key, seed_items, zc)
        else:
            words = note_keywords(self.zotero, seed_key)
            if words is not None:
                self.cfg["collect"]["keywords"] = words
        self.log(f"キーワード: {'、'.join(self.cfg['collect']['keywords']) or '(なし)'}")
        for item in seed_items:
            pid = self.store.upsert(zotero_item_to_paper(item), status="seed", overwrite_title=True)
            self.store.papers[pid]["status"] = "seed"
            seen.add(pid)
        for item in (self.zotero.collection_items(self.inbox_key) if self.inbox_key else []):
            tags = {t.get("tag") for t in item["data"].get("tags", [])}
            pid = self.store.upsert(zotero_item_to_paper(item), status="candidate", overwrite_title=True)
            p = self.store.papers[pid]
            seen.add(pid)
            if p["status"] == "seed":
                continue
            before = p["status"]
            if zc["reject_tag"] in tags:
                p["status"] = "rejected"
            elif zc["accept_tag"] in tags:
                p["status"] = "accepted"
            elif before not in ("accepted",):
                p["status"] = "candidate"
            if p["status"] != before and p["status"] in ("accepted", "rejected"):
                self.report[p["status"]].append(p["title"])
        # Zoteroから消された候補・採用論文は「不採用」扱いにする
        for pid, p in self.store.papers.items():
            if p.get("zotero_key") and pid not in seen and p["status"] in ("candidate", "accepted", "seed"):
                p["status"] = "rejected"
                self.report["rejected"].append(p["title"] + "(Zoteroから削除)")
        self.log(f"Zotero同期: 種・採用 {len(self.store.active_ids())} 本")

    # ---------- 書誌情報の補完 ----------
    def enrich(self):
        for pid in sorted(self.store.active_ids()):
            if pid not in self.store.papers:  # 途中で他の登録とまとめられた
                continue
            p = self.store.papers[pid]
            if p.get("oa_checked"):
                continue
            try:
                found = self.oa.by_doi(p["doi"]) if p.get("doi") else self.oa.by_title(p.get("title", ""))
            except Exception as e:  # noqa: BLE001
                self.report["errors"].append(f"OpenAlex検索失敗: {p.get('title')}: {e}")
                continue
            p["oa_checked"] = True
            if found:
                p["oa_refs"] = found.pop("referenced_works", [])
                found.pop("title", None)
                self.store.attach(pid, found)

    # ---------- ③ 参考文献をたどって集める ----------
    def _s2_refs(self, p):
        """Semantic Scholarの参考文献(引用文・引用意図つき)。失敗したら None を返し、次回にやり直す。"""
        try:
            refs = self.s2.references(doi=p.get("doi"), title=None if p.get("doi") else p.get("title"))
            p["s2_tried"] = True
            return refs
        except Exception as e:  # noqa: BLE001
            self.report["errors"].append(f"Semantic Scholar取得失敗(次回やり直します): {p.get('title')}: {e}")
            return None

    def collect(self):
        # 以前Semantic Scholarから取れなかった論文は、引用文・引用意図だけ取り直す(1回10本まで)
        retry = [pid for pid in sorted(self.store.active_ids())
                 if self.store.papers[pid].get("refs_fetched") and not self.store.papers[pid].get("s2_tried")][:10]
        for pid in retry:
            p = self.store.papers[pid]
            for ref in self._s2_refs(p) or []:
                dst = self.store.upsert(ref["paper"])
                self.store.add_edge(pid, dst, ref["contexts"], ref["intents"], ref["influential"])
        for pid in sorted(self.store.active_ids()):
            if pid not in self.store.papers:
                continue
            p = self.store.papers[pid]
            if p.get("refs_fetched"):
                continue
            oa_refs = p.get("oa_refs") or []
            s2_refs = self._s2_refs(p)
            try:
                metas = self.oa.many(oa_refs) if oa_refs else {}
            except Exception as e:  # noqa: BLE001
                self.report["errors"].append(f"OpenAlex参考文献取得失敗: {p.get('title')}: {e}")
                metas = {}
            for meta in metas.values():
                meta.pop("referenced_works", None)
                dst = self.store.upsert(meta)
                self.store.add_edge(pid, dst)
            for ref in s2_refs or []:
                dst = self.store.upsert(ref["paper"])
                self.store.add_edge(pid, dst, ref["contexts"], ref["intents"], ref["influential"])
            p["refs_fetched"] = True
            p["refs_count"] = len(metas) + len(s2_refs or [])
            if p["refs_count"] == 0:
                p["refs_missing"] = True
                self.report["no_refs"].append(p.get("title"))
        self.log(f"収集後: 論文 {len(self.store.papers)} 件, 引用関係 {len(self.store.edges)} 件")

    def score(self):
        c = self.cfg["collect"]
        kws = [k.lower() for k in c.get("keywords", [])]
        active = self.store.active_ids()
        citing = {}
        for e in self.store.edges.values():
            if e["source"] in active:
                citing.setdefault(e["target"], set()).add(e["source"])
        for pid, p in self.store.papers.items():
            if p["status"] not in ("pool", "candidate"):
                continue
            srcs = citing.get(pid, set())
            text = f"{p.get('title', '')} {p.get('abstract', '')}".lower()
            hits = [k for k in kws if k in text]
            s = c["weight_cited_by_accepted"] * len(srcs)
            s += min(c["max_keyword_bonus"], c["weight_keyword"] * len(hits))
            s += min(2.0, math.log10((p.get("cited_by_count") or 0) + 1) / 1.5)
            p["score"] = round(s, 1)
            p["why"] = {"cited_by": sorted(self.store.papers[x]["title"] for x in srcs), "keywords": hits}

    def push_candidates(self):
        c = self.cfg["collect"]
        pool = [(pid, p) for pid, p in self.store.papers.items()
                if p["status"] == "pool" and p.get("score", 0) >= c["min_score"]]
        pool.sort(key=lambda x: (-x[1]["score"], -(x[1].get("cited_by_count") or 0)))
        # 受信箱に未判断の候補がたまっているときは、追加を控える(毎朝の実行で受信箱があふれないように)
        waiting = sum(1 for p in self.store.papers.values() if p["status"] == "candidate")
        room = max(0, c.get("max_pending_candidates", 20) - waiting)
        pool = pool[:min(c["max_new_candidates_per_run"], room)]
        if not pool:
            if waiting:
                self.report["pending_note"] = (f"受信箱に未判断の候補が {waiting} 本あるため、新しい候補の追加を控えました。"
                                               "採用・不採用のタグを付けると、次の実行で新しい候補が届きます。")
            return
        items = [paper_to_zotero_item(p, self.inbox_key) for _, p in pool]
        keys = self.zotero.create_items(items)
        notes = []
        for (pid, p), key in zip(pool, keys):
            if not key:
                continue
            p["status"], p["zotero_key"], p["pushed_at"] = "candidate", key, now()
            self.store._index(pid, p)
            self.report["new_candidates"].append(f"{p['title']}(点数 {p['score']})")
            why = "".join(f"<li>{html.escape(t)}</li>" for t in p["why"]["cited_by"])
            kw = "、".join(p["why"]["keywords"]) or "なし"
            notes.append({"itemType": "note", "parentItem": key, "tags": [{"tag": self.note_tag}],
                          "note": f"<h2>論文マップ:候補になった理由</h2><p>点数 {p['score']}</p>"
                                  f"<p>この論文を参考文献に挙げている種・採用論文:</p><ul>{why}</ul>"
                                  f"<p>一致したキーワード:{html.escape(kw)}</p>"
                                  f"<p>採用するなら「{self.cfg['zotero']['accept_tag']}」、"
                                  f"不要なら「{self.cfg['zotero']['reject_tag']}」のタグを付けてください。</p>"})
        if notes:
            self.zotero.create_items(notes)
        self.log(f"Zoteroに候補を {len(notes)} 件追加")

    # ---------- ④ 紐づける ----------
    def relate(self):
        rc = self.cfg["relate"]
        active = self.store.active_ids()
        todo = [(eid, e) for eid, e in sorted(self.store.edges.items())
                if e["source"] in active and e["target"] in active
                and e.get("label_source") not in ("gemini", "manual")]
        # AIで判定する前の線(候補につながる線も)には、Semantic Scholarの引用意図で仮の関係を付けておく
        for e in self.store.edges.values():
            if not e.get("label") and e.get("label_source") != "manual":
                lab = label_from_intents(e.get("intents"))
                e["label"], e["label_source"] = (lab, "s2_intent") if lab else (None, "none")
        if not self.gemini:
            self.report["relate_note"] = "Gemini APIキーが未設定のため、引用意図による仮の分類のみです。"
            return
        size, used = rc["batch_size"], 0
        for i in range(0, len(todo), size):
            if used >= rc["max_requests_per_run"]:
                self.report["relate_note"] = f"判定の上限に達したため、残り {len(todo) - i} 件は次回に判定します。"
                break
            batch = todo[i:i + size]
            items = []
            for n, (eid, e) in enumerate(batch):
                a, b = self.store.papers[e["source"]], self.store.papers[e["target"]]
                items.append({"id": f"p{n}", "a_title": a.get("title"), "a_abstract": a.get("abstract"),
                              "a_year": a.get("year"), "b_title": b.get("title"),
                              "b_abstract": b.get("abstract"), "b_year": b.get("year"),
                              "contexts": e.get("contexts", [])})
            used += 1
            try:
                res = self.gemini.classify(items)
            except Exception as ex:  # noqa: BLE001
                self.report["errors"].append(f"Geminiでの判定に失敗(次回再試行): {ex}")
                break
            for n, (eid, e) in enumerate(batch):
                r = res.get(f"p{n}")
                if r:
                    e.update(r)
                    e["label_source"], e["judged_at"] = "gemini", now()
                    self.report["judged"] += 1
        self.log(f"関係を判定: {self.report['judged']} 件")

    # ---------- 手で直した関係(地図の編集モード → Zoteroの「関係の修正」ノート) ----------
    def apply_corrections(self):
        fixes = parse_corrections(self.zotero.collection_notes(self.seed_key))
        applied = set()
        for (src, dst), (label, memo) in fixes.items():
            if src not in self.store.papers or dst not in self.store.papers or src == dst:
                self.report["errors"].append(f"関係の修正を反映できませんでした(論文が見つからない): {src} -> {dst}")
                continue
            eid = f"{src} > {dst}"
            e = self.store.edges.get(eid)
            if e is None:
                e = self.store.edges[self.store.add_edge(src, dst)]
                e["manual_added"] = True
            e.update({"label": None if label == "hidden" else label, "hidden": label == "hidden",
                      "label_source": "manual", "reason": memo or "手動で設定", "evidence": "",
                      "confidence": "high"})
            applied.add(eid)
        # ノートから消された修正は元に戻す(手で足した線は消し、AIの判定に戻す)
        for eid, e in list(self.store.edges.items()):
            if e.get("label_source") == "manual" and eid not in applied:
                if e.get("manual_added"):
                    del self.store.edges[eid]
                else:
                    for k in ("label", "reason", "evidence", "confidence", "hidden"):
                        e.pop(k, None)
                    e["label_source"] = "none"
        if applied:
            self.log(f"手で直した関係: {len(applied)} 件")
        self.report["manual"] = len(applied)

    # ---------- ① Zoteroへ書き戻す ----------
    def note_html(self, pid):
        out_rows, in_rows = [], []
        for e in self.store.edges.values():
            if e.get("label") is None or e.get("hidden"):
                continue
            if e["source"] == pid and self.store.papers[e["target"]]["status"] in ACTIVE:
                out_rows.append((self.store.papers[e["target"]], e))
            elif e["target"] == pid and self.store.papers[e["source"]]["status"] in ACTIVE:
                in_rows.append((self.store.papers[e["source"]], e))

        def rows(lst):
            if not lst:
                return "<p>(なし)</p>"
            li = []
            for other, e in sorted(lst, key=lambda x: x[0].get("year") or 0):
                lab = LABELS.get(e["label"], e["label"])
                tag = {"gemini": "", "manual": "(手動)"}.get(e.get("label_source"), "(仮:引用意図より)")
                reason = f" — {html.escape(e['reason'])}" if e.get("reason") else ""
                li.append(f"<li><b>{lab}</b>{tag}:{html.escape(other.get('title', ''))}"
                          f"({other.get('year') or ''}){reason}</li>")
            return "<ul>" + "".join(li) + "</ul>"
        return (f"<h2>{html.escape(self.cfg['map']['title'])}:関係(自動更新)</h2>"
                "<h3>この論文が引用している論文</h3>" + rows(out_rows) +
                "<h3>この論文を引用している論文</h3>" + rows(in_rows))

    def writeback(self):
        active = self.store.active_ids()
        changed = 0
        for pid in sorted(active):
            p = self.store.papers[pid]
            if not p.get("zotero_key"):
                continue
            related = set()
            for e in self.store.edges.values():
                if e.get("label") is None or e.get("hidden"):
                    continue
                other = e["target"] if e["source"] == pid else e["source"] if e["target"] == pid else None
                if other in active and self.store.papers[other].get("zotero_key"):
                    related.add(self.store.papers[other]["zotero_key"])
            body = self.note_html(pid)
            digest = hashlib.sha1((body + "|".join(sorted(related))).encode()).hexdigest()
            if p.get("note_hash") == digest:
                continue
            try:
                if related:
                    self.zotero.add_relations(p["zotero_key"], sorted(related))
                self.zotero.upsert_note(p["zotero_key"], body, self.note_tag)
                p["note_hash"] = digest
                changed += 1
            except Exception as e:  # noqa: BLE001
                self.report["errors"].append(f"Zoteroへの書き戻し失敗: {p.get('title')}: {e}")
        self.log(f"Zoteroへ書き戻し: {changed} 本")

    def run(self, write_zotero=True):
        self.dry_run = not write_zotero
        self.sync_zotero()
        self.enrich()
        self.collect()
        self.apply_corrections()
        self.score()
        if write_zotero:
            self.push_candidates()
        self.relate()
        if write_zotero:
            self.writeback()
        self.store.meta["last_run"] = now()
        return self.report
