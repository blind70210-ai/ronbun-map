"""論文マッピングシステムを1回動かす。

使い方:
  python run.py            … 通常実行(Zoteroへの追加・書き戻しも行う)
  python run.py --dry-run  … Zoteroには書き込まず、集める・判定・地図づくりだけ試す
  python run.py --map-only … 保存済みデータから地図だけ作り直す

必要な環境変数(GitHubでは Settings > Secrets に登録):
  ZOTERO_USER_ID, ZOTERO_API_KEY, OPENALEX_API_KEY
  GEMINI_API_KEY(なくても動くが、関係は仮の分類のみ)
  S2_API_KEY(任意)
"""
import argparse
import os
import sys

import yaml

from ronbun_map.gemini import Gemini
from ronbun_map.mapgen import write_map, write_report
from ronbun_map.openalex import OpenAlex
from ronbun_map.pipeline import Pipeline
from ronbun_map.s2 import SemanticScholar
from ronbun_map.store import Store
from ronbun_map.zotero import Zotero

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--map-only", action="store_true")
    ap.add_argument("--config", default=os.path.join(HERE, "config.yaml"))
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    store = Store(os.path.join(HERE, "data", "graph.json"))

    if not args.map_only:
        env = os.environ.get
        missing = [k for k in ("ZOTERO_USER_ID", "ZOTERO_API_KEY", "OPENALEX_API_KEY") if not env(k)]
        if missing:
            sys.exit("環境変数が設定されていません: " + ", ".join(missing))
        gemini = None
        if env("GEMINI_API_KEY"):
            rc = cfg["relate"]
            gemini = Gemini(env("GEMINI_API_KEY"), rc["gemini_model"], rc["seconds_between_requests"])
        pipe = Pipeline(cfg, store,
                        zotero=Zotero(env("ZOTERO_USER_ID"), env("ZOTERO_API_KEY")),
                        openalex=OpenAlex(env("OPENALEX_API_KEY")),
                        s2=SemanticScholar(env("S2_API_KEY")),
                        gemini=gemini)
        try:
            pipe.run(write_zotero=not args.dry_run)
        finally:
            # 途中で止まっても、そこまでの結果は保存して次回に続きから進める
            if not args.dry_run:
                store.save()
            write_report(pipe.report, os.path.join(HERE, "data", "report.md"), store)

    n, e = write_map(store, os.path.join(HERE, "docs"), cfg["map"]["title"], cfg["map"]["show_candidates"])
    print(f"地図を作成しました: 論文 {n} 本, 関係 {e} 本 → docs/index.html")


if __name__ == "__main__":
    main()
