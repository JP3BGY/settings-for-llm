# 3 者レビューゲート（codex / agy / claude）

各論文リポジトリ（private）から呼び出して使う共通 Reusable Workflow（`.github/workflows/pr-review-gate-reusable.yml`）と判定スクリプト（`.github/scripts/pr_review_gate.js`）です。

## 運用ルール

1. **作成者の識別**（ラベル優先）
   - `author:codex` / `author:agy` / `author:claude` ラベルを 1 つ付与する
   - またはブランチ名を `codex/*` / `agy/*` / `claude/*`（または `codex-*` / `agy-*` / `claude-*`）で始める
2. **自動ラベル付与（assign 代わり）**
   - 作成者以外の 2 者に `needs-review:<agent>` ラベルを自動付与し、OK 確認後は自動削除する
3. **OK / 差し戻し**
   - コメントまたは PR レビュー本文に `<!-- REVIEW-OK: <agent> sha=<7桁以上の最新HEAD> -->` を書く（推奨）
   - または `ok:<agent>` ラベルを付ける（新規 push の `synchronize` 時に自動削除）
   - 差し戻す場合は後のコメント／レビューに `<!-- REVIEW-NG: <agent> -->` を書く
4. **必須ステータスチェック名**
   - 各リポジトリの **Settings → Rules → Rulesets**（または Branch protection rules）で **`review-gate / 2 approvals`** を必須チェックに登録する
