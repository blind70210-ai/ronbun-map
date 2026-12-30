"""Zotero Web API: コレクションの読み取り、候補の追加、関連アイテムとノートの書き戻し。"""
import re

from .http import HttpClient
from .openalex import clean_doi

BASE = "https://api.zotero.org"
NOTE_TAG = "論文マップ:自動"
CANDIDATE_TAG = "論文マップ:候補"


def item_doi(data):
    doi = clean_doi(data.get("DOI"))
    if doi:
        return doi
    m = re.search(r"(?im)^\s*DOI:\s*(\S+)", data.get("extra") or "")
    if m:
        return clean_doi(m.group(1))
    m = re.search(r"10\.\d{4,9}/\S+", data.get("url") or "")
    return clean_doi(m.group(0)) if m else None


class Zotero:
    def __init__(self, user_id, api_key, http=None):
        self.uid = str(user_id)
        self.http = http or HttpClient(min_interval=0.3)
        self.headers = {"Zotero-API-Key": api_key, "Zotero-API-Version": "3"}
        self.prefix = f"{BASE}/users/{self.uid}"

    def item_uri(self, key):
        return f"http://zotero.org/users/{self.uid}/items/{key}"

    def _get_all(self, path, params=None):
        out, start = [], 0
        while True:
            p = {"format": "json", "limit": 100, "start": start}
            p.update(params or {})
            resp = self.http.request("GET", self.prefix + path, headers=self.headers, params=p)
            resp.raise_for_status()
            rows = resp.json()
            out.extend(rows)
            if len(rows) < 100:
                return out
            start += 100

    def collections_full(self):
        """すべてのコレクション: [{key, name, parent}](parent は親コレクションのキー、最上位なら None)"""
        return [{"key": c["key"], "name": c["data"]["name"], "parent": c["data"].get("parentCollection") or None}
                for c in self._get_all("/collections")]

    def collections(self):
        return {c["name"]: c["key"] for c in self.collections_full()}

    def find_collection(self, name, parent=None):
        for c in self.collections_full():
            if c["name"] == name and (parent is None or c["parent"] == parent):
                return c["key"]
        return None

    def ensure_collection(self, name, parent=None):
        """コレクションを探し、なければ作る。parent を渡すと、その中のサブコレクションにする。"""
        key = self.find_collection(name, parent)
        if key:
            return key
        body = {"name": name}
        if parent:
            body["parentCollection"] = parent
        resp = self.http.request("POST", self.prefix + "/collections", headers=self.headers, json=[body])
        resp.raise_for_status()
        return resp.json()["successful"]["0"]["key"]

    def collection_notes(self, key):
        """コレクションに直接入っている単独のノート(本文のHTML)。"""
        return [i["data"].get("note", "") for i in self._get_all(f"/collections/{key}/items/top")
                if i["data"].get("itemType") == "note"]

    def collection_items(self, key):
        """コレクション直下の論文(ノートや添付ファイルを除く)。"""
        items = self._get_all(f"/collections/{key}/items/top")
        return [i for i in items if i["data"].get("itemType") not in ("note", "attachment")]

    def create_items(self, items):
        """新しいアイテムを作り、作った順にキー(作れなかったものはNone)を返す。"""
        keys = []
        for i in range(0, len(items), 50):
            chunk = items[i:i + 50]
            resp = self.http.request("POST", self.prefix + "/items", headers=self.headers, json=chunk)
            resp.raise_for_status()
            ok = resp.json().get("successful", {})
            keys.extend((ok.get(str(n)) or {}).get("key") for n in range(len(chunk)))
        return keys

    def get_item(self, key):
        resp = self.http.request("GET", f"{self.prefix}/items/{key}", headers=self.headers)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()

    def add_relations(self, key, related_keys):
        """「関連アイテム」に追加する。手で付けた関連は消さず、足すだけ。"""
        item = self.get_item(key)
        if not item:
            return False
        rel = dict(item["data"].get("relations") or {})
        cur = rel.get("dc:relation") or []
        if isinstance(cur, str):
            cur = [cur]
        want = list(dict.fromkeys(cur + [self.item_uri(k) for k in related_keys if k != key]))
        if want == cur:
            return False
        rel["dc:relation"] = want
        resp = self.http.request("PATCH", f"{self.prefix}/items/{key}", json={"relations": rel},
                                 headers={**self.headers, "If-Unmodified-Since-Version": str(item["version"])})
        resp.raise_for_status()
        return True

    def upsert_note(self, parent_key, html, tag=NOTE_TAG):
        """このシステムが書いた子ノートを更新する(なければ作る)。マップごとにタグで見分ける。"""
        children = self._get_all(f"/items/{parent_key}/children")
        for c in children:
            d = c["data"]
            if d.get("itemType") == "note" and any(t.get("tag") == tag for t in d.get("tags", [])):
                if d.get("note") == html:
                    return False
                resp = self.http.request("PATCH", f"{self.prefix}/items/{c['key']}", json={"note": html},
                                         headers={**self.headers, "If-Unmodified-Since-Version": str(c["version"])})
                resp.raise_for_status()
                return True
        self.create_items([{"itemType": "note", "parentItem": parent_key, "note": html,
                            "tags": [{"tag": tag}]}])
        return True


def paper_to_zotero_item(paper, collection_key):
    item_type = "book" if paper.get("work_type") == "book" else "journalArticle"
    item = {
        "itemType": item_type,
        "title": paper.get("title") or "",
        "creators": [{"creatorType": "author", "name": a} for a in paper.get("authors", [])],
        "date": str(paper.get("year") or ""),
        "DOI": paper.get("doi") or "",
        "url": f"https://doi.org/{paper['doi']}" if paper.get("doi") else "",
        "abstractNote": paper.get("abstract") or "",
        "tags": [{"tag": CANDIDATE_TAG}],
        "collections": [collection_key],
    }
    if item_type == "journalArticle":
        item["publicationTitle"] = paper.get("venue") or ""
    else:
        item.pop("DOI")
        item["extra"] = f"DOI: {paper['doi']}" if paper.get("doi") else ""
    return item
