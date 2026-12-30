"""data/graph.json に論文(ノード)と引用関係(エッジ)をためておく。"""
import json
import os
import re
from datetime import datetime, timezone

ACTIVE = ("seed", "accepted")
STATUS_JA = {"seed": "種", "accepted": "採用", "candidate": "候補(未判断)",
             "rejected": "不採用", "pool": "未提示"}


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm_title(t):
    return re.sub(r"[\s\W_]+", "", (t or "").lower())


class Store:
    def __init__(self, path):
        self.path = path
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = {}
        self.papers = data.get("papers", {})
        self.edges = data.get("edges", {})
        self.meta = data.get("meta", {})
        self._reindex()

    def _reindex(self):
        self.idx = {}
        for pid, p in self.papers.items():
            self._index(pid, p)

    def _index(self, pid, p):
        for k in ("doi", "openalex_id", "s2_id", "zotero_key"):
            if p.get(k):
                self.idx[(k, p[k])] = pid
        if p.get("title") and len(norm_title(p["title"])) >= 12:
            self.idx[("title", norm_title(p["title"]))] = pid

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.meta["updated_at"] = now()
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"meta": self.meta, "papers": self.papers, "edges": self.edges},
                      f, ensure_ascii=False, indent=1, sort_keys=True)

    def find(self, paper):
        for k in ("doi", "openalex_id", "s2_id", "zotero_key"):
            if paper.get(k) and (k, paper[k]) in self.idx:
                return self.idx[(k, paper[k])]
        t = norm_title(paper.get("title"))
        if len(t) >= 12 and ("title", t) in self.idx:
            return self.idx[("title", t)]
        return None

    @staticmethod
    def make_pid(paper):
        for k, prefix in (("doi", "doi:"), ("openalex_id", "oa:"), ("s2_id", "s2:"), ("zotero_key", "zot:")):
            if paper.get(k):
                return prefix + paper[k]
        return "t:" + norm_title(paper.get("title"))[:60]

    def upsert(self, paper, status="pool", overwrite_title=False):
        """同じ論文がすでにあれば情報を足し、なければ新しく登録する。登録先のIDを返す。"""
        pid = self.find(paper)
        if pid is None:
            pid = self.make_pid(paper)
            self.papers[pid] = {"status": status, "added_at": now()}
        p = self.papers[pid]
        for k, v in paper.items():
            if v in (None, "", []) or k == "status":
                continue
            if k == "title" and p.get("title") and not overwrite_title:
                continue
            if k in ("abstract", "venue") and p.get(k) and len(p[k]) >= len(str(v)):
                continue
            p[k] = v
        self._index(pid, p)
        return pid

    def attach(self, pid, fields):
        """pidの論文に情報を足す。同じ論文が別IDで登録済みなら1つにまとめる。"""
        p = self.papers[pid]
        for k, v in fields.items():
            if v in (None, "", []) or p.get(k) not in (None, "", []):
                continue
            other = self.idx.get((k, v)) if k in ("doi", "openalex_id", "s2_id") else None
            p[k] = v
            if other and other != pid and other in self.papers:
                self.merge(pid, other)
        self._index(pid, p)

    def merge(self, keep, drop):
        d = self.papers.pop(drop)
        k = self.papers[keep]
        for key, v in d.items():
            if key != "status" and k.get(key) in (None, "", []):
                k[key] = v
        new_edges = {}
        for e in self.edges.values():
            s = keep if e["source"] == drop else e["source"]
            t = keep if e["target"] == drop else e["target"]
            if s == t:
                continue
            eid = f"{s} > {t}"
            e["source"], e["target"] = s, t
            if eid in new_edges:
                old = new_edges[eid]
                old["contexts"] = list(dict.fromkeys(old["contexts"] + e["contexts"]))[:5]
                old["intents"] = sorted(set(old["intents"]) | set(e["intents"]))
            else:
                new_edges[eid] = e
        self.edges = new_edges
        self._reindex()

    def add_edge(self, src, dst, contexts=None, intents=None, influential=None):
        if src == dst:
            return None
        eid = f"{src} > {dst}"
        e = self.edges.setdefault(eid, {"source": src, "target": dst, "contexts": [], "intents": []})
        if contexts:
            e["contexts"] = list(dict.fromkeys(e["contexts"] + contexts))[:5]
        if intents:
            e["intents"] = sorted(set(e["intents"]) | set(intents))
        if influential:
            e["influential"] = True
        return eid

    def active_ids(self):
        return {pid for pid, p in self.papers.items() if p.get("status") in ACTIVE}
