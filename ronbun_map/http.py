"""HTTPの共通処理: 混雑時(429)や一時的なエラーは待ってからやり直す。"""
import time

import requests

USER_AGENT = "ronbun-map/1.0 (personal literature mapping)"


class HttpClient:
    def __init__(self, min_interval=0.0, max_retries=5):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.min_interval = min_interval
        self.max_retries = max_retries
        self._last = 0.0

    def request(self, method, url, **kw):
        kw.setdefault("timeout", 60)
        wait = 2.0
        for attempt in range(self.max_retries + 1):
            gap = time.time() - self._last
            if gap < self.min_interval:
                time.sleep(self.min_interval - gap)
            self._last = time.time()
            try:
                resp = self.session.request(method, url, **kw)
            except requests.RequestException:
                if attempt == self.max_retries:
                    raise
                time.sleep(wait)
                wait *= 2
                continue
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                retry_after = resp.headers.get("Retry-After")
                time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else wait)
                wait *= 2
                continue
            return resp
        return resp

    def get_json(self, url, **kw):
        resp = self.request("GET", url, **kw)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()
