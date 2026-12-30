"""OpenAlex: 論文の書誌情報と参考文献リスト(referenced_works)を取得する。"""
from .http import HttpClient

BASE = "https://api.openalex.org"
FIELDS = ("id,doi,title,display_name,publication_year,authorships,abstract_inverted_index,"
          "referenced_works,cited_by_count,primary_location,type")


def short_id(oa_id):
    return oa_id.rsplit("/", 1)[-1] if oa_id else None


def clean_doi(doi):
    if not doi:
        return None
    doi = doi.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:", "https://dx.doi.org/"):
        if doi.startswith(prefix):
            doi = doi[len(prefix):]
    return doi or None


def abstract_from_index(inv):
    if not inv:
        return ""
    pos = []
    for word, places in inv.items():
        for p in places:
            pos.append((p, word))
    pos.sort()
    text = " ".join(w for _, w in pos)
    return text[:1500]


def to_paper(w):
    """OpenAlexの1件を、このシステムの論文データの形に変える。"""
    src = ((w.get("primary_location") or {}).get("source") or {})
    return {
        "title": w.get("display_name") or w.get("title") or "(タイトル不明)",
        "year": w.get("publication_year"),
        "authors": [a["author"]["display_name"] for a in (w.get("authorships") or [])
                    if a.get("author", {}).get("display_name")][:10],
        "doi": clean_doi(w.get("doi")),
        "openalex_id": short_id(w.get("id")),
        "abstract": abstract_from_index(w.get("abstract_inverted_index")),
        "venue": src.get("display_name"),
        "cited_by_count": w.get("cited_by_count") or 0,
        "work_type": w.get("type"),
        "referenced_works": [short_id(r) for r in (w.get("referenced_works") or [])],
    }


class OpenAlex:
    def __init__(self, api_key=None, http=None):
        self.api_key = api_key
        self.http = http or HttpClient(min_interval=0.15)

    def _params(self, extra=None):
        p = {"select": FIELDS}
        if self.api_key:
            p["api_key"] = self.api_key
        if extra:
            p.update(extra)
        return p

    def by_doi(self, doi):
        w = self.http.get_json(f"{BASE}/works/doi:{doi}", params=self._params())
        return to_paper(w) if w else None

    def by_title(self, title):
        """DOIがない論文(日本語論文に多い)をタイトルで探す。よく一致したものだけ返す。"""
        data = self.http.get_json(f"{BASE}/works", params=self._params(
            {"search": title[:200], "per_page": 3}))
        for w in (data or {}).get("results", []):
            cand = (w.get("display_name") or "").replace(" ", "").lower()
            want = title.replace(" ", "").lower()
            if cand and (cand == want or (len(want) > 15 and (want in cand or cand in want))):
                return to_paper(w)
        return None

    def many(self, ids):
        """OpenAlex IDのリストから書誌情報をまとめて取る(50件ずつ)。"""
        out = {}
        ids = [i for i in dict.fromkeys(ids) if i]
        for i in range(0, len(ids), 50):
            chunk = ids[i:i + 50]
            data = self.http.get_json(f"{BASE}/works", params=self._params(
                {"filter": "openalex:" + "|".join(chunk), "per_page": 50}))
            for w in (data or {}).get("results", []):
                p = to_paper(w)
                out[p["openalex_id"]] = p
        return out
