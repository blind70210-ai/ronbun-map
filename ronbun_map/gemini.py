"""Gemini API(無料枠): 引用文と要旨から、論文どうしの論理的な関係を判定する。"""
import json

from .http import HttpClient

LABELS = {
    "supports": "支持",
    "contradicts": "反論・批判",
    "extends": "拡張・発展",
    "uses_method": "方法・枠組みの借用",
    "compares": "比較・対比",
    "background": "背景として言及",
}

# Semantic Scholarの引用意図から、AIなしで決める場合の対応
S2_INTENT_TO_LABEL = {"methodology": "uses_method", "result": "compares", "background": "background"}

PROMPT = """あなたは教育学の研究者です。論文A(引用する側)が論文B(引用される側)をどのような論理的関係で引用しているかを判定してください。

ラベルは次のどれか1つ:
- supports: AがBの主張・知見を支持し、根拠として使っている
- contradicts: AがBに反論・批判している、または異なる結果を示している
- extends: AがBの理論・モデル・手法を発展・拡張している
- uses_method: AがBの方法・尺度・枠組み・分析手順をそのまま借りている
- compares: AがBと自分の結果や立場を比較・対比している
- background: 背景知識として触れているだけ

判断の材料は「引用文」(AのなかでBに言及している箇所)を最優先し、なければ両者の要旨から推測してください。
推測しかできない場合は confidence を low にしてください。

次の各ペアについて、JSONの配列だけを返してください。形式:
[{{"id": "ペアのid", "label": "ラベル", "reason": "理由を日本語で1文", "evidence": "根拠にした引用文(なければ空文字)", "confidence": "high|medium|low"}}]

ペア一覧:
{pairs}
"""


def _clip(s, n):
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[:n] + "…"


def build_pairs_text(items):
    blocks = []
    for it in items:
        ctx = "\n".join(f"    - {_clip(c, 400)}" for c in it["contexts"]) or "    (引用文なし)"
        blocks.append(
            f"id: {it['id']}\n"
            f"  A: {_clip(it['a_title'], 200)} ({it.get('a_year') or '年不明'})\n"
            f"  Aの要旨: {_clip(it['a_abstract'], 500) or '(なし)'}\n"
            f"  B: {_clip(it['b_title'], 200)} ({it.get('b_year') or '年不明'})\n"
            f"  Bの要旨: {_clip(it['b_abstract'], 400) or '(なし)'}\n"
            f"  引用文:\n{ctx}")
    return "\n\n".join(blocks)


class Gemini:
    def __init__(self, api_key, model, seconds_between=13, http=None):
        self.api_key = api_key
        self.model = model
        self.http = http or HttpClient(min_interval=seconds_between, max_retries=3)

    def classify(self, items):
        """items: [{id, a_title, a_abstract, a_year, b_title, b_abstract, b_year, contexts}] → {id: 結果}"""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = {
            "contents": [{"parts": [{"text": PROMPT.format(pairs=build_pairs_text(items))}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        }
        resp = self.http.request("POST", url, json=body, headers={"x-goog-api-key": self.api_key})
        if resp.status_code != 200:
            raise RuntimeError(f"Gemini API エラー {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return parse_result(text)


def parse_result(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("["):]
    rows = json.loads(text)
    out = {}
    for r in rows if isinstance(rows, list) else []:
        label = r.get("label")
        if r.get("id") and label in LABELS:
            out[str(r["id"])] = {
                "label": label,
                "reason": _clip(r.get("reason"), 200),
                "evidence": _clip(r.get("evidence"), 300),
                "confidence": r.get("confidence") if r.get("confidence") in ("high", "medium", "low") else "medium",
            }
    return out


def label_from_intents(intents):
    for intent in ("methodology", "result", "background"):
        if intent in (intents or []):
            return S2_INTENT_TO_LABEL[intent]
    return None
