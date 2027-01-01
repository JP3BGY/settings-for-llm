'use strict';

const AGENTS = ['codex', 'agy'];
const LEGACY_AUTHOR_AGENTS = ['claude'];
const AUTHOR_AGENTS = [...AGENTS, ...LEGACY_AUTHOR_AGENTS];

const LABEL_SPECS = {
  'author:codex': { color: '1d76db', description: 'PR authored by codex' },
  'author:agy': { color: '0e8a16', description: 'PR authored by agy (Antigravity)' },
  'needs-review:codex': { color: 'fbca04', description: 'Review required from codex' },
  'needs-review:agy': { color: 'fbca04', description: 'Review required from agy (Antigravity)' },
  'ok:codex': { color: '0e8a16', description: 'Approved for current HEAD by codex' },
  'ok:agy': { color: '0e8a16', description: 'Approved for current HEAD by agy (Antigravity)' },
};

const OK_MARKER_RE = /<!--\s*REVIEW-OK\s*:\s*(codex|agy)(?:\s+sha=([0-9a-fA-F]{7,40}))?\s*-->/gi;
const NG_MARKER_RE = /<!--\s*REVIEW-(?:NG|RESET|CHANGES)\s*:\s*(codex|agy)\s*-->/gi;

function resolveAuthor(headRef, labelNames) {
  const authorLabels = labelNames
    .map((n) => n.toLowerCase())
    .filter((n) => n.startsWith('author:'))
    .map((n) => n.slice('author:'.length))
    .filter((a) => AUTHOR_AGENTS.includes(a));

  const uniqueLabels = [...new Set(authorLabels)];
  if (uniqueLabels.length > 1) {
    return {
      author: null,
      source: null,
      error: `複数の author:* ラベルが付いています: ${uniqueLabels.map((a) => `author:${a}`).join(', ')}`,
    };
  }
  if (uniqueLabels.length === 1) {
    return { author: uniqueLabels[0], source: `label author:${uniqueLabels[0]}`, error: null };
  }

  const ref = String(headRef || '').toLowerCase();
  for (const agent of AUTHOR_AGENTS) {
    if (ref.startsWith(`${agent}/`) || ref.startsWith(`${agent}-`)) {
      return { author: agent, source: `branch prefix ${headRef}`, error: null };
    }
  }

  return {
    author: null,
    source: null,
    error:
      'PR 作成者を判定できません。`author:codex` / `author:agy` のいずれか 1 つのラベルを付けるか、' +
      'ブランチ名を `codex/*` / `agy/*` で始めてください。',
  };
}

function shaMatches(markerSha, headSha) {
  if (!markerSha) return false;
  const m = markerSha.toLowerCase();
  const h = String(headSha || '').toLowerCase();
  return h.length >= 7 && m.length >= 7 && h.startsWith(m);
}

/**
 * Evaluate approval state from labels, issue comments, and PR reviews.
 *
 * @param {object} input
 * @param {string} input.headRef - PR head branch name
 * @param {string} input.headSha - PR head commit SHA (40 hex chars)
 * @param {string[]} input.labelNames - Current PR label names
 * @param {Array<{body?: string, created_at?: string, updated_at?: string, id?: number, url?: string}>} input.comments
 * @param {Array<{body?: string, submitted_at?: string, state?: string, commit_id?: string, id?: number, url?: string}>} input.reviews
 * @param {boolean} [input.isSynchronize] - True on pull_request synchronize events (clears stale ok:* labels)
 */
function evaluateGate({ headRef, headSha, labelNames, comments, reviews, isSynchronize = false }) {
  const normalizedLabels = (labelNames || []).map((n) => String(n));
  const lowerLabels = new Set(normalizedLabels.map((n) => n.toLowerCase()));

  const legacyClaudeLabels = ['needs-review:claude', 'ok:claude'].filter((l) => lowerLabels.has(l));
  const staleOkLabels = isSynchronize
    ? AGENTS.map((a) => `ok:${a}`).filter((l) => lowerLabels.has(l))
    : [];

  const activeLabels = new Set(
    [...lowerLabels].filter((l) => !staleOkLabels.includes(l) && !legacyClaudeLabels.includes(l))
  );

  const authorInfo = resolveAuthor(headRef, [...activeLabels]);
  if (!authorInfo.author) {
    return {
      ok: false,
      author: null,
      authorSource: null,
      error: authorInfo.error,
      required: [],
      approvals: {},
      labelsToAdd: [],
      labelsToRemove: [...new Set([...staleOkLabels, ...legacyClaudeLabels])],
      summary: authorInfo.error,
    };
  }

  const required = AGENTS.filter((a) => a !== authorInfo.author);
  const events = [];

  for (const c of comments || []) {
    if (!c || !c.body) continue;
    const ts = Date.parse(c.updated_at || c.created_at || '') || 0;
    events.push({ kind: 'comment', ts, body: c.body, ref: c.url || `comment#${c.id || ''}` });
  }
  for (const r of reviews || []) {
    if (!r || !r.body) continue;
    if (String(r.state || '').toUpperCase() === 'DISMISSED') continue;
    const ts = Date.parse(r.submitted_at || '') || 0;
    events.push({ kind: 'review', ts, body: r.body, ref: r.url || `review#${r.id || ''}` });
  }
  events.sort((a, b) => a.ts - b.ts);

  // Track latest marker verdict per active agent for the current headSha.
  const markerState = {};
  for (const ev of events) {
    OK_MARKER_RE.lastIndex = 0;
    let m;
    while ((m = OK_MARKER_RE.exec(ev.body)) !== null) {
      const agent = m[1].toLowerCase();
      const sha = m[2] || '';
      if (shaMatches(sha, headSha)) {
        markerState[agent] = { status: 'ok', source: `${ev.kind} marker (sha=${sha.slice(0, 7)})`, ref: ev.ref };
      }
    }
    NG_MARKER_RE.lastIndex = 0;
    while ((m = NG_MARKER_RE.exec(ev.body)) !== null) {
      const agent = m[1].toLowerCase();
      markerState[agent] = { status: 'ng', source: `${ev.kind} reset/ng marker`, ref: ev.ref };
    }
  }

  const approvals = {};
  for (const agent of required) {
    const labelOk = activeLabels.has(`ok:${agent}`);
    const marker = markerState[agent];

    if (marker && marker.status === 'ok') {
      approvals[agent] = { approved: true, source: marker.source, ref: marker.ref };
    } else if (labelOk && (!marker || marker.status !== 'ng')) {
      approvals[agent] = { approved: true, source: `label ok:${agent}`, ref: '' };
    } else if (marker && marker.status === 'ng') {
      approvals[agent] = { approved: false, source: marker.source, ref: marker.ref };
    } else {
      approvals[agent] = { approved: false, source: 'pending', ref: '' };
    }
  }

  const labelsToAdd = [];
  const labelsToRemove = [...staleOkLabels, ...legacyClaudeLabels];

  for (const agent of AGENTS) {
    const needsLabel = `needs-review:${agent}`;
    const shouldHaveNeeds = required.includes(agent) && !approvals[agent].approved;
    const hasNeeds = lowerLabels.has(needsLabel);
    if (shouldHaveNeeds && !hasNeeds) {
      labelsToAdd.push(needsLabel);
    } else if (!shouldHaveNeeds && hasNeeds) {
      labelsToRemove.push(needsLabel);
    }
  }

  const pending = required.filter((a) => !approvals[a].approved);
  const ok = pending.length === 0;
  const shortSha = String(headSha || '').slice(0, 7);

  const lines = [
    `### 2 者レビューゲート判定（${ok ? '✅ PASS' : '⏳ LOCKED'}）`,
    '',
    `- **作成者**: \`${authorInfo.author}\`（判定根拠: ${authorInfo.source}）`,
    `- **対象コミット**: \`${shortSha}\` (\`${headSha}\`)`,
    '',
    '| エージェント | 役割 | 状態 | 根拠 |',
    '|---|---|---|---|',
  ];

  if (!AGENTS.includes(authorInfo.author)) {
    lines.push(`| \`${authorInfo.author}\` | 作成者（旧） | — | 対象外 |`);
  }
  for (const agent of AGENTS) {
    if (agent === authorInfo.author) {
      lines.push(`| \`${agent}\` | 作成者 | — | 対象外 |`);
    } else {
      const st = approvals[agent];
      lines.push(`| \`${agent}\` | レビュアー | ${st.approved ? '✅ OK' : '⏳ 未承認'} | ${st.source} |`);
    }
  }

  if (!ok) {
    lines.push('');
    lines.push('#### 未承認レビュアー用 OK マーカー（最新 HEAD 向け）');
    for (const agent of pending) {
      lines.push(`- \`${agent}\`: \`<!-- REVIEW-OK: ${agent} sha=${shortSha} -->\`（またはラベル \`ok:${agent}\` を付与）`);
    }
  }

  return {
    ok,
    author: authorInfo.author,
    authorSource: authorInfo.source,
    error: null,
    required,
    approvals,
    labelsToAdd,
    labelsToRemove: [...new Set(labelsToRemove)],
    summary: lines.join('\n'),
  };
}

module.exports = {
  AGENTS,
  LEGACY_AUTHOR_AGENTS,
  LABEL_SPECS,
  resolveAuthor,
  shaMatches,
  evaluateGate,
};
