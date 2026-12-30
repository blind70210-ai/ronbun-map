"""テスト用の偽API。ネットにつながずに処理全体の流れを確かめる。"""
import itertools

from ronbun_map.zotero import NOTE_TAG

_keys = (f"K{n:07d}" for n in itertools.count(1))


class FakeZotero:
    def __init__(self, uid="123"):
        self.uid = uid
        self.cols = {}          # name -> key
        self.items = {}         # key -> {"key","version","data"}

    def item_uri(self, key):
        return f"http://zotero.org/users/{self.uid}/items/{key}"

    def collections(self):
        return dict(self.cols)

    def ensure_collection(self, name):
        if name not in self.cols:
            self.cols[name] = next(_keys)
        return self.cols[name]

    def add(self, col_name, **data):
        key = next(_keys)
        data.setdefault("itemType", "journalArticle")
        data.setdefault("tags", [])
        data["collections"] = [self.ensure_collection(col_name)]
        self.items[key] = {"key": key, "version": 1, "data": data}
        return key

    def collection_items(self, col_key):
        return [i for i in self.items.values()
                if col_key in i["data"].get("collections", [])
                and i["data"]["itemType"] not in ("note", "attachment")]

    def create_items(self, items):
        keys = []
        for it in items:
            key = next(_keys)
            self.items[key] = {"key": key, "version": 1, "data": dict(it)}
            keys.append(key)
        return keys

    def get_item(self, key):
        return self.items.get(key)

    def add_relations(self, key, related):
        d = self.items[key]["data"]
        rel = d.setdefault("relations", {})
        cur = rel.get("dc:relation", [])
        rel["dc:relation"] = list(dict.fromkeys(cur + [self.item_uri(k) for k in related]))
        return True

    def upsert_note(self, parent, html):
        for i in self.items.values():
            d = i["data"]
            if d.get("parentItem") == parent and any(t["tag"] == NOTE_TAG for t in d.get("tags", [])):
                d["note"] = html
                return True
        self.create_items([{"itemType": "note", "parentItem": parent, "note": html, "tags": [{"tag": NOTE_TAG}]}])
        return True

    def notes_of(self, parent):
        return [i["data"]["note"] for i in self.items.values() if i["data"].get("parentItem") == parent]


def W(oa, title, year, doi=None, refs=(), authors=("Taro Yamada",), abstract="", cited=10):
    return {"title": title, "year": year, "authors": list(authors), "doi": doi, "openalex_id": oa,
            "abstract": abstract, "venue": "Journal of Teacher Education", "cited_by_count": cited,
            "work_type": "article", "referenced_works": list(refs)}


class FakeOpenAlex:
    def __init__(self, works):
        self.works = {w["openalex_id"]: w for w in works}

    def by_doi(self, doi):
        for w in self.works.values():
            if w["doi"] == doi:
                return dict(w)
        return None

    def by_title(self, title):
        for w in self.works.values():
            if w["title"] == title:
                return dict(w)
        return None

    def many(self, ids):
        return {i: dict(self.works[i]) for i in ids if i in self.works}


class FakeS2:
    def __init__(self, refs_by_doi):
        self.refs = refs_by_doi

    def references(self, doi=None, title=None):
        return self.refs.get(doi)


class FakeGemini:
    def __init__(self):
        self.calls = 0

    def classify(self, items):
        self.calls += 1
        out = {}
        for it in items:
            ctx = " ".join(it["contexts"])
            label = "uses_method" if "framework" in ctx else "extends" if "extend" in ctx else "supports"
            out[it["id"]] = {"label": label, "reason": f"{it['b_title'][:10]}を踏まえている",
                             "evidence": it["contexts"][0] if it["contexts"] else "", "confidence": "medium"}
        return out
