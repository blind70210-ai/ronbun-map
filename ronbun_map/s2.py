"""Semantic Scholar: 参考文献ごとの「引用文」と「引用意図」を取得する。"""
from .http import HttpClient
from .openalex import clean_doi

BASE = "https://api.semanticscholar.org/graph/v1"
REF_FIELDS = "contexts,intents,isInfluential,title,year,externalIds,authors,abstract,venue,citationCount"


class SemanticScholar:
    def __init__(self, api_key=None, http=None):
        self.http = http or HttpClient(min_interval=1.1 if not api_key else 1.0)
        self.headers = {"x-api-key": api_key} if api_key else {}

    def references(self, doi=None, title=None):
        """論文の参考文献を返す。各要素: {paper:{...}, contexts:[...], intents:[...], influential:bool}"""
        if doi:
            pid = f"DOI:{doi}"
        elif title:
            found = self.http.get_json(f"{BASE}/paper/search/match", headers=self.headers,
                                       params={"query": title[:300], "fields": "paperId,title"})
            data = (found or {}).get("data") or []
            if not data:
                return None
            pid = data[0]["paperId"]
        else:
            return None
        out, offset = [], 0
        while True:
            data = self.http.get_json(f"{BASE}/paper/{pid}/references", headers=self.headers,
                                      params={"fields": REF_FIELDS, "limit": 500, "offset": offset})
            if not data:
                return out or None
            for row in data.get("data") or []:
                cited = row.get("citedPaper") or {}
                if not cited.get("title"):
                    continue
                ext = cited.get("externalIds") or {}
                out.append({
                    "paper": {
                        "title": cited.get("title"),
                        "year": cited.get("year"),
                        "authors": [a.get("name") for a in (cited.get("authors") or []) if a.get("name")][:10],
                        "doi": clean_doi(ext.get("DOI")),
                        "s2_id": cited.get("paperId"),
                        "abstract": (cited.get("abstract") or "")[:1500],
                        "venue": cited.get("venue"),
                        "cited_by_count": cited.get("citationCount") or 0,
                    },
                    "contexts": [c for c in (row.get("contexts") or []) if c][:5],
                    "intents": row.get("intents") or [],
                    "influential": bool(row.get("isInfluential")),
                })
            if data.get("next") is None:
                return out
            offset = data["next"]
