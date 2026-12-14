# ja-math-glossary（保守用メモ。Claude はこのファイルを読む必要はない）

## 構成
- SKILL.md：手順・常に守る規則・使わない訳（×）の一覧
- data/glossary.tsv：辞書本体（タブ区切り、9列）
- data/sources.tsv：出典一覧（ID・文献・URL）
- data/corpus.tsv：英語見出し・分野・出典 ID・箇所・言語・本文の表記・使用される意味・確認の範囲。1行1用例
- data/variants.tsv：日本語などの異表記（正規形・異表記を「;」区切り）。検索時に両方を正規形に揃えて照合する
- scripts/lookup.py：検索スクリプト（Python 3 標準ライブラリのみ）

## 更新

先に一次資料の本文で用語を確認し、英語・日本語の用例をそれぞれ `data/corpus.tsv` に記録します。語が一致するだけでなく、指す概念と条件も照合します。その情報を基に辞書を更新し、確認の範囲も記載してください。既存の全項目にコーパスが整備済みという意味ではありません。

1. data/glossary.tsv に行を追加・修正する（表計算ソフトで編集してよい。保存形式はタブ区切り・UTF-8）。
2. 英語列には見出し語を一つだけ書く（1 行 1 概念）。綴りの似ていない同義語・略語は「英語の別表記」列に「; 」区切りで書く。訳が異なる別概念は別の行にする。
3. 「意味」には訳語を選ぶための一言の説明を、一般的な形で大まかに書く（30 字程度。定義ではない）。厳密さは出典で補う。文献によって意味が異なる語は、その旨を一言書き、出典欄に用法ごとの文献を「ID（定義番号：用法）」の形で挙げる。
4. 新しい出典は data/sources.tsv に ID を追加する。日本語の表記ゆれで引けない語があれば data/variants.tsv に追加する。
5. 備考に「× 訳語」（使わない訳。備考の先頭か「、」の直後に書く）を追加した場合は、SKILL.md の「使わない訳」の表にも同じ行を追加する。
6. フォルダごと ZIP にして、各環境に置き直す。

## 配置
- Claude（アプリ）：Customize → Skills → ＋ → スキルをアップロード（ZIP）
- ChatGPT：Skills → Create → Upload from your computer（対象プランは OpenAI のヘルプを参照）
- Claude Code：~/.claude/skills/ja-math-glossary/
- Codex：~/.agents/skills/ja-math-glossary/
- その他の Agent Skills 対応ツール：各ツールの説明に従う（https://agentskills.io）
