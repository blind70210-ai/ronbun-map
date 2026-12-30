"""論文マッピングシステムを1回動かす(config.yaml にあるすべてのマップを順に処理する)。

使い方:
  python run.py              … 通常実行(Zoteroへの追加・書き戻しも行う)
  python run.py --dry-run    … Zoteroには書き込まず、集める・判定・地図づくりだけ試す
  python run.py --map-only   … 保存済みデータから地図だけ作り直す
  python run.py --only main  … 指定したマップだけ処理する

必要な環境変数(GitHubでは Settings > Secrets に登録):
  ZOTERO_USER_ID, ZOTERO_API_KEY, OPENALEX_API_KEY
  GEMINI_API_KEY(なくても動くが、関係は仮の分類のみ)
  S2_API_KEY(任意)
"""
import argparse
import os
import shutil
import sys

import yaml

from ronbun_map.config import load_projects
from ronbun_map.gemini import Gemini
from ronbun_map.mapgen import write_map, write_portal, write_report
from ronbun_map.openalex import OpenAlex
from ronbun_map.pipeline import Pipeline
from ronbun_map.s2 import SemanticScholar
from ronbun_map.store import ACTIVE, Store
from ronbun_map.zotero import Zotero

HERE = os.path.dirname(os.path.abspath(__file__))
DATA, DOCS = os.path.join(HERE, "data"), os.path.join(HERE, "docs")


def migrate_single_map_layout():
    """以前の1マップ形式(data/graph.json, docs/index.html が地図)から、マップごとのフォルダへ移す。"""
    old = os.path.join(DATA, "graph.json")
    new_dir = os.path.join(DATA, "main")
    if os.path.exists(old) and not os.path.exists(os.path.join(new_dir, "graph.json")):
        os.makedirs(new_dir, exist_ok=True)
        shutil.move(old, os.path.join(new_dir, "graph.json"))
        if os.path.exists(os.path.join(DATA, "report.md")):
            shutil.move(os.path.join(DATA, "report.md"), os.path.join(new_dir, "report.md"))
        print("データを data/main/ に移しました")
    old_json = os.path.join(DOCS, "graph.json")
    if os.path.exists(old_json):
        os.remove(old_json)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--map-only", action="store_true")
    ap.add_argument("--only", help="このidのマップだけ処理する")
    ap.add_argument("--config", default=os.path.join(HERE, "config.yaml"))
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        projects = load_projects(yaml.safe_load(f))
    migrate_single_map_layout()

    clients = None
    if not args.map_only:
        env = os.environ.get
        missing = [k for k in ("ZOTERO_USER_ID", "ZOTERO_API_KEY", "OPENALEX_API_KEY") if not env(k)]
        if missing:
            sys.exit("環境変数が設定されていません: " + ", ".join(missing))
        rc = projects[0]["relate"]
        # Geminiは全マップで1つを使い回し、リクエストの間隔を守る
        gemini = (Gemini(env("GEMINI_API_KEY"), rc["gemini_model"], rc["seconds_between_requests"])
                  if env("GEMINI_API_KEY") else None)
        clients = dict(zotero=Zotero(env("ZOTERO_USER_ID"), env("ZOTERO_API_KEY")),
                       openalex=OpenAlex(env("OPENALEX_API_KEY")),
                       s2=SemanticScholar(env("S2_API_KEY")), gemini=gemini)

    stores, failed = {}, []
    for cfg in projects:
        pid = cfg["id"]
        stores[pid] = Store(os.path.join(DATA, pid, "graph.json"))
        if args.map_only or (args.only and args.only != pid):
            continue
        print(f"===== マップ「{cfg['map']['title']}」({pid}) =====")
        pipe = Pipeline(cfg, stores[pid], **clients)
        try:
            pipe.run(write_zotero=not args.dry_run)
        except SystemExit as e:  # 設定の誤りなど。他のマップは続ける
            pipe.report["errors"].append(str(e))
            failed.append(pid)
            print(e)
        except Exception as e:  # noqa: BLE001  途中で止まっても、そこまでの結果は保存して次回に続きから進める
            pipe.report["errors"].append(f"途中で止まりました: {e}")
            failed.append(pid)
            print(f"エラー: {e}")
        finally:
            if not args.dry_run:
                stores[pid].save()
            os.makedirs(os.path.join(DATA, pid), exist_ok=True)
            write_report(pipe.report, os.path.join(DATA, pid, "report.md"), stores[pid])

    # 地図づくり(すべてのマップ)と、一覧ページ
    summary = []
    for cfg in projects:
        st = stores[cfg["id"]]
        statuses = [p.get("status") for p in st.papers.values()]
        summary.append({"id": cfg["id"], "title": cfg["map"]["title"],
                        "active": sum(s in ACTIVE for s in statuses),
                        "candidates": statuses.count("candidate"),
                        "edges": 0, "updated": (st.meta.get("updated_at") or "")[:10]})
    for cfg, s in zip(projects, summary):
        n, e = write_map(stores[cfg["id"]], os.path.join(DOCS, cfg["id"]), cfg["map"]["title"],
                         cfg["map"]["show_candidates"], cfg["id"],
                         [{"id": m["id"], "title": m["title"]} for m in summary])
        s["edges"] = e
        print(f"地図を作成: {cfg['map']['title']} … 論文 {n} 本, 関係 {e} 本 → docs/{cfg['id']}/")
    write_portal(DOCS, summary)
    if failed:
        sys.exit("エラーのあったマップ: " + ", ".join(failed) + "(data/<id>/report.md を確認してください)")


if __name__ == "__main__":
    main()
