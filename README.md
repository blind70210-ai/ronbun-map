# 論文マッピングシステム(費用ゼロ版)

Zoteroにある論文を「種」にして、毎週自動で次の処理を行います。

1. **集める**:種と採用済みの論文の参考文献をたどり、関心に近い論文を点数順に選んで、Zoteroの「論文マップ_受信箱」に候補として入れます。
2. **人が選ぶ**:候補に「採用」か「不採用」のタグを付けます。採用した論文は、次回からその参考文献もたどります。
3. **紐づける**:種・採用論文どうしの引用について、引用文と要旨をGemini(無料枠)が読み、関係を判定します。関係の種類は「支持/反論・批判/拡張・発展/方法・枠組みの借用/比較・対比/背景として言及」です。
4. **マップにする**:操作できるWeb地図をGitHub Pagesに公開します。あわせて、Zoteroの「関連アイテム」と子ノートに関係を書き戻します。

費用はかかりません。GitHub(公開リポジトリ)、OpenAlex、Semantic Scholar、Gemini APIの無料枠、Zotero APIだけで動きます。

---

## はじめに用意するもの(30分ほど)

### 1. APIキーを4つ取る

| 名前 | 取り方 | 注意 |
|---|---|---|
| `ZOTERO_USER_ID` | zotero.org にログインして zotero.org/settings/keys を開くと表示される「Your user ID for use in API calls」の数字 | |
| `ZOTERO_API_KEY` | 同じページの「Create new private key」で作る | **「Allow library access」と「Allow write access」の両方にチェック** |
| `OPENALEX_API_KEY` | openalex.org で無料アカウントを作る → openalex.org/settings/api | 支払い情報は不要 |
| `GEMINI_API_KEY` | Google AI Studio(aistudio.google.com)→「Get API key」 | **請求先アカウントは登録しない**(無料枠のまま使うため) |
| `S2_API_KEY`(任意) | semanticscholar.org の API ページで申請 | なくても動きます(少し遅くなるだけ) |

### 2. GitHubにこのフォルダを置く

1. github.com で無料アカウントを作り、「New repository」で **Public** のリポジトリを作ります(例:`ronbun-map`)。
   - 無料プランでGitHub Pagesを使えるのは公開リポジトリだけです。公開されるのは論文の題名・要旨・関係の判定結果で、APIキーは公開されません。
2. このフォルダの中身をすべてアップロードします(「Add file」→「Upload files」)。`.github` フォルダも忘れずに入れてください。

### 3. キーを登録する

リポジトリの **Settings → Secrets and variables → Actions → New repository secret** で、上の表の名前どおりに1つずつ登録します。

### 4. 地図の公開を設定する

**Settings → Pages** で、Source を「Deploy from a branch」、Branch を `main`、フォルダを `/docs` にして Save します。
地図のURLは `https://(ユーザー名).github.io/ronbun-map/` になります(マップが1つならそのまま地図に、2つ以上なら一覧が開きます)。

### 5. 設定ファイルを直す

`config.yaml` のいちばん下、`projects` の `seed_collection` を、Zoteroで種にするコレクションの名前(完全一致)に書き換えます。`title`(地図の題名)と関心キーワード(`keywords`)も研究テーマに合わせて調整してください。

### 6. 1回目を手動で動かす

**Actions → 論文マップの更新 → Run workflow** を押します。数分から20分ほどで終わります。そのあとは毎週日曜の朝6時ごろに自動で動きます。

---

## 毎週の使い方

1. Zoteroの「論文マップ_受信箱」を開きます。新しい候補には、候補になった理由が子ノートとして付いています。
2. 読みたい論文には `採用`、不要な論文には `不採用` のタグを付けます。削除しても不採用と同じ扱いになります。判断を保留したい論文は、そのまま置いておけば大丈夫です。
3. 次回の実行で、採用した論文の参考文献がたどられ、関係が判定され、地図が更新されます。
4. 結果の要約は `data/<id>/report.md`(最初のマップなら `data/main/report.md`)で確認できます。

## 地図の見方

- **●濃い紺=種、●青=採用、○点線=候補(未判断)**。丸が大きいほど、つながりが多い論文です。
- 線は「引用する論文 → 引用される論文」の向きで、色が関係の種類を表します。**点線は仮の分類**(AIで判定する前の、引用意図からの推定)です。
- 丸を押すと詳細が出ます。「Zoteroで開く」を押すと、PCのZoteroでその論文が選ばれます。
- 上の欄で検索、関係の種類の絞り込み、「年代順」への並べ替えができます。
- 右下の「＋」「－」「全体」で拡大・縮小できます。キーボードの「+」「-」「0」(全体)、マウスのホイールでも操作できます。
- マップが2つ以上あるときは、左上のマップ名を押すと切り替えられます。

## マップ(研究テーマ)を増やす

`config.yaml` の `projects` に、`- id:` から始まるかたまりを書き足します(ファイル内に見本があります)。

- `id`:半角英数字の短い名前。地図のURL(`…/ronbun-map/<id>/`)になるので、後から変えない
- `seed_collection`:そのテーマの種を入れたZoteroのコレクション
- `inbox_collection`:**マップごとに別の名前**にする(例:`論文マップ_受信箱_修論2案`)
- `keywords`:そのテーマの関心キーワード

Geminiの判定は、マップごとに `max_requests_per_run` 回まで行います。マップを増やしたら、無料枠に収まるように、この値を小さくすることも検討してください。
結果のレポートは `data/<id>/report.md` に、マップごとに出ます。

## 調整したいとき(`config.yaml`)

- 候補が多すぎる → `min_score` を上げる、または `max_new_candidates_per_run` を下げる
- 候補が少なすぎる → `min_score` を下げる、またはキーワードを増やす
- Geminiでエラーが出る → `gemini_model` を、Google AI Studioに表示されているモデル名に変える。または `seconds_between_requests` を増やす

## 知っておいてほしい限界

- **日本語の教育系論文は、参考文献データが取れないことが多いです。** 取れなかった論文は `data/<id>/report.md` に一覧で出ます(PDFから参考文献を抜き出す機能は、次の段階で追加する予定です)。
- **Geminiの判定は推測を含みます。** 確からしさ(高・中・低)と根拠の引用文を一緒に表示するので、論文に使う前には原文を確認してください。また、無料枠では入力した内容がGoogleのサービス改善に使われることがあります。送っているのは、公開されている論文の題名・要旨・引用文だけです。
- **無料枠の上限は変わることがあります。** 上限に達した分の判定は、次回に回されます。

## 自分のPCで試すとき

```bash
pip install -r requirements.txt
# Windows(PowerShell)の場合は $env:ZOTERO_USER_ID="..." のように設定する
export ZOTERO_USER_ID=... ZOTERO_API_KEY=... OPENALEX_API_KEY=... GEMINI_API_KEY=...
python run.py --dry-run   # Zoteroに書き込まずに試す
python run.py --only main # 1つのマップだけ処理する
python run.py             # 本番
python tests/test_pipeline.py   # ネットにつながずに動作を確かめる
```

## この先の予定

- Notion連携(論文データベースとリレーション、地図の埋め込み)。地図のURLはNotionの「埋め込み」でそのまま表示できます
- 日本語論文のPDFから参考文献を抜き出す処理
