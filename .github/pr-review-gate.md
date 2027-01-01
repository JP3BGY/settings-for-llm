# 2 者相互レビューゲート（codex / agy）

各論文リポジトリから呼び出して使う共通 Reusable Workflow（`.github/workflows/pr-review-gate-reusable.yml`）と判定スクリプト（`.github/scripts/pr_review_gate.js`）です（`claude` 不在の `codex` / `agy` 2 者相互レビュー運用）。

## 運用ルール

1. **作成者の識別**（ラベル優先）
   - `author:codex` / `author:agy` ラベルを 1 つ付与する（過去の `author:claude` も旧作成者識別のみ互換維持）
   - またはブランチ名を `codex/*` / `agy/*`（または `codex-*` / `agy-*`）で始める
2. **自動ラベル付与（assign 代わり）**
   - 作成者以外のもう 1 者（`codex` 作成なら `agy`、`agy` 作成なら `codex`；旧 `claude` 作成 PR の場合は `codex` と `agy` の両者）に `needs-review:<agent>` ラベルを自動付与し、OK 確認後は自動削除する（旧 `needs-review:claude` / `ok:claude` が残っている場合も自動削除する）
3. **OK / 差し戻し**
   - コメントまたは PR レビュー本文に `<!-- REVIEW-OK: <agent> sha=<7桁以上の最新HEAD> -->` を書く（推奨；`<agent>` は `codex` または `agy`）
   - または `ok:<agent>` ラベルを付ける（新規 push の `synchronize` 時に自動削除）
   - 差し戻す場合は後のコメント／レビューに `<!-- REVIEW-NG: <agent> -->` を書く
4. **必須ステータスチェック名（互換維持）**
   - 既存リポジトリの Rulesets 設定との後方互換性のため、チェックコンテキスト識別子は **`review-gate / 2 approvals`**（ローカル実行リポジトリでは **`local-review / 2 approvals`**）をそのまま維持する
