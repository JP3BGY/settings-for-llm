#!/usr/bin/env python3
"""英日対訳辞書（data/glossary.tsv）から、指定した語に該当する行だけを出力する。

使い方（パスはこのスキルのフォルダを基準にする）:
  python3 scripts/lookup.py order isogeny "union bound"   英語で引く（複数可）
  python3 scripts/lookup.py 秘匿性 シミュレーター           日本語で逆引き（自動判定）
  python3 scripts/lookup.py --field 群論 order             分野（大分類・小分類の部分一致）で絞る
  python3 scripts/lookup.py --forbidden                     使わない訳（×）の一覧
  python3 scripts/lookup.py --fields                        分野の一覧と語数

表記ゆれへの対応:
  英語: 大文字小文字、ハイフン・空白の有無（zero-knowledge / zero knowledge / multiparty / multi-party）、
        複数形・ラテン語複数（isogenies, formulae）、所有格（Boole's）、発音記号（Vélu）、
        英綴り（-isation, -our）、ギリシャ文字（Σ-protocol = sigma protocol）、語順、軽い綴り誤り。
  日本語: 全角半角、中黒・空白の有無、語末の長音（シミュレーター / シミュレータ）、
        data/variants.tsv に登録した異表記（線形 / 線型 など）、軽い表記差。
  同義語・略語（union bound と Boole's inequality、MPC など）は綴りが似ていないので照合では拾えない。
  これらは辞書の「英語の別表記」列（「;」区切り）に書いておけば、見出し語と同じく一致として引ける。
標準ライブラリのみ使用。辞書全体を出力する機能は意図的に設けていない。
"""
import argparse
import csv
import difflib
import functools
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GLOSSARY = ROOT / "data" / "glossary.tsv"
SOURCES = ROOT / "data" / "sources.tsv"
VARIANTS = ROOT / "data" / "variants.tsv"

GREEK = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ζ": "zeta", "η": "eta",
         "θ": "theta", "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu", "ν": "nu", "ξ": "xi",
         "ο": "omicron", "π": "pi", "ρ": "rho", "σ": "sigma", "ς": "sigma", "τ": "tau", "υ": "upsilon",
         "φ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega"}
IRREGULAR = {"formulae": "formula", "lemmata": "lemma", "indices": "index", "matrices": "matrix",
             "vertices": "vertex", "schemata": "schema", "criteria": "criterion", "phenomena": "phenomenon",
             "radii": "radius", "loci": "locus", "foci": "focus", "tori": "torus", "moduli": "modulus"}
STOP = {"of", "the", "a", "an", "in", "on", "for", "to", "with", "over", "at", "by"}
FORBID = re.compile(r"(?:^|、)\s*×")  # 使わない訳の印（備考の先頭か「、」の直後の ×）
CJK = re.compile(r"[぀-ヿ㐀-鿿]")
KATA = "ァ-ヴ"


def load(path: Path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


# ---------- 正規化 ----------
def strip_latin_accents(s: str) -> str:
    out = []
    for ch in unicodedata.normalize("NFD", s):
        if unicodedata.category(ch) == "Mn" and out and out[-1].isascii():
            continue  # ラテン文字の発音記号だけ落とす（日本語の濁点は残す）
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def base_fold(s: str) -> str:
    if s.isascii():
        return s.lower()
    s = unicodedata.normalize("NFKC", s)
    s = strip_latin_accents(s).casefold()
    for a, b in (("’", "'"), ("‘", "'"), ("‐", "-"), ("‑", "-"), ("–", "-"), ("—", "-"), ("−", "-")):
        s = s.replace(a, b)
    s = "".join(GREEK.get(c, c) for c in s)
    return s


def load_variant_map():
    m = {}
    for r in load(VARIANTS):
        canon = base_fold(r.get("正規形", "")).strip()
        for v in re.split(r"[;；]", r.get("異表記", "")):
            v = base_fold(v).strip()
            if v and canon:
                m[v] = canon
    return dict(sorted(m.items(), key=lambda kv: -len(kv[0])))  # 長い表記から置換


VMAP = load_variant_map()


def apply_variants(s: str) -> str:
    for v, c in VMAP.items():
        s = s.replace(v, c)
    return s


_STEM_CACHE = {}


def stem(w: str) -> str:
    r = _STEM_CACHE.get(w)
    if r is None:
        r = _STEM_CACHE[w] = _stem(w)
    return r


def _stem(w: str) -> str:
    if w in IRREGULAR:
        return IRREGULAR[w]
    if w.endswith("isation"):
        w = w[:-7] + "ization"
    elif len(w) > 5:
        for a, b in (("ised", "ized"), ("ises", "izes"), ("ise", "ize")):
            if w.endswith(a):
                w = w[: -len(a)] + b
                break
    if w.endswith("our") and len(w) > 4:
        w = w[:-3] + "or"
    if len(w) <= 3:
        return w
    if w.endswith("bility"):
        return w[:-6] + "ble"
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith("sses"):
        return w[:-2]
    if w.endswith(("ses", "xes", "zes", "ches", "shes")):
        return w[:-2]
    if w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


_POSS = re.compile(r"'s\b")
_WORD = re.compile(r"[a-z0-9]+")


@functools.lru_cache(maxsize=None)
def en_tokens(s: str):
    s = apply_variants(base_fold(s)) if VMAP else base_fold(s)
    s = _POSS.sub("", s).replace("'", "")
    return tuple(stem(t) for t in _WORD.findall(s) if t not in STOP)


def token_set_with_joins(toks):
    e = set(toks)
    e.update(a + b for a, b in zip(toks, toks[1:]))  # multi party = multiparty, non adaptive = nonadaptive
    return e


@functools.lru_cache(maxsize=None)
def ja_fold(s: str) -> str:
    s = apply_variants(base_fold(s))
    s = re.sub(r"[\s・･]", "", s)
    s = re.sub(rf"(?<=[{KATA}])ー(?![{KATA}])", "", s)  # 語末の長音
    return s


# ---------- 索引 ----------
def build_index(rows, need_en=True, need_ja=True):
    alias_col = "英語の別表記" if rows and "英語の別表記" in rows[0] else None
    idx = []
    for r in rows:
        e = {"row": r, "ntok": 0}
        idx.append(e)
        if need_ja:
            ja = re.sub(r"「[^」]*」", "", r["訳語"])
            ja_parts = set()
            for p in re.split(r"[／/、]", ja):
                if p.strip():
                    ja_parts.add(ja_fold(p))
                    ja_parts.add(ja_fold(re.sub(r"[(（][^)）]*[)）]", "", p)))
                    ja_parts.add(ja_fold(re.sub(r"[()（）]", "", p)))
            ja_parts.discard("")
            e["ja"] = ja_parts
        if not need_en:
            continue
        en = r["英語"] + (" / " + r[alias_col].replace(";", " / ") if alias_col and r.get(alias_col) else "")
        no_paren = re.sub(r"[(（][^)）]*[)）]", " ", en)
        parts = [p for p in re.split(r"\s*/\s*", no_paren) if p.strip()]
        variants = {"".join(en_tokens(p)) for p in parts + [en, no_paren]}
        variants.discard("")
        toks = en_tokens(en)
        e.update({"variants": variants, "tset": token_set_with_joins(toks), "ntok": len(set(toks)),
                  "tbase": set(toks), "psets": [set(en_tokens(p)) for p in parts]})
    return idx


def ratio(a, b):
    la, lb = len(a), len(b)
    if not la or not lb or 2 * min(la, lb) / (la + lb) < 0.8:
        return 0.0
    m = difflib.SequenceMatcher(None, a, b)
    if m.real_quick_ratio() < 0.8 or m.quick_ratio() < 0.8:
        return 0.0
    return m.ratio()


def score_en(e, q, fuzzy=True):
    qt = en_tokens(q)
    if not qt:
        return 0, ""
    qc = "".join(qt)
    if qc in e["variants"]:
        return 100, "一致"
    qset = set(qt)
    covered_exact = all(t in e["tset"] or any(t + u in e["tset"] for u in qt) or any(u + t in e["tset"] for u in qt)
                        for t in qt)
    if covered_exact:
        if qset == e["tbase"] or qset in e["psets"]:
            return 95, "一致（語順・表記ゆれ）"
        return 80, "部分一致"
    if not fuzzy:
        return 0, ""
    # 綴り誤り・軽い表記差
    best_var = max((ratio(qc, v) for v in e["variants"]), default=0.0)
    if best_var >= 0.85:
        return 60 + int(20 * best_var), f"類似（{best_var:.2f}）"
    worst = 1.0
    for t in qt:
        if t in e["tset"]:
            continue
        r = max((ratio(t, u) for u in e["tset"] if len(u) >= 4), default=0.0)
        if r < 0.85 or len(t) < 4:
            return 0, ""
        worst = min(worst, r)
    return 55 + int(20 * worst), f"類似（{worst:.2f}）"


def score_ja(e, q, fuzzy=True):
    qf = ja_fold(q)
    if not qf:
        return 0, ""
    if qf in e["ja"]:
        return 100, "一致"
    if len(qf) >= 2 and any(qf in p or (len(p) >= 2 and p in qf) for p in e["ja"]):
        return 80, "部分一致"
    if not fuzzy:
        return 0, ""
    best = max((ratio(qf, p) for p in e["ja"]), default=0.0)
    if best >= 0.8:
        return 60 + int(20 * best), f"類似（{best:.2f}）"
    return 0, ""


def in_field(row, field):
    if not field:
        return True
    f = base_fold(field)
    return f in base_fold(row["大分類"]) or f in base_fold(row["小分類"])


def source_ids(cell):
    return re.findall(r"\b([SP]\d+)", cell or "")


def fmt(i, row, tag=""):
    head = f"{i}. [{row['大分類']}/{row['小分類']}] {row['英語']} → {row['訳語']}" + (f"  〔{tag}〕" if tag else "")
    tail = []
    for key in ("英語の別表記", "意味", "確認", "備考", "出典"):
        v = (row.get(key) or "").strip()
        if v and v != "—":
            tail.append(f"{key}: {v}")
    return head + ("\n   " + "｜".join(tail) if tail else "")


def main():
    ap = argparse.ArgumentParser(description="英日対訳辞書の検索")
    ap.add_argument("terms", nargs="*")
    ap.add_argument("--ja", action="store_true", help="日本語として引く（通常は自動判定）")
    ap.add_argument("--en", action="store_true", help="英語として引く（通常は自動判定）")
    ap.add_argument("--field", default="", help="大分類・小分類の部分一致で絞る")
    ap.add_argument("--max", type=int, default=8, help="1語あたりの最大件数")
    ap.add_argument("--forbidden", action="store_true", help="使わない訳（×）の一覧")
    ap.add_argument("--fields", action="store_true", help="分野の一覧と語数")
    a = ap.parse_args()

    rows = load(GLOSSARY)
    srcs = {r["ID"]: r for r in load(SOURCES)}
    used = []

    if a.fields:
        counts = {}
        for r in rows:
            k = f"{r['大分類']}/{r['小分類']}"
            counts[k] = counts.get(k, 0) + 1
        for k, n in sorted(counts.items()):
            print(f"{k}\t{n}")
        return
    if a.forbidden:
        print("== 使わない訳（×）==")
        hits = [r for r in rows if FORBID.search(r.get("備考") or "") and in_field(r, a.field)]
        for i, r in enumerate(hits, 1):
            print(fmt(i, r))
            used += source_ids(r["出典"])
    if not a.terms and not a.forbidden:
        ap.print_help()
        return

    is_ja = [a.ja or (not a.en and CJK.search(t) is not None) for t in a.terms]
    rows_f = [r for r in rows if in_field(r, a.field)]
    idx = build_index(rows_f, need_en=not all(is_ja), need_ja=any(is_ja))
    for t, ja in zip(a.terms, is_ja):
        scorer = score_ja if ja else score_en
        scored = []
        for fuzzy in (False, True):  # まず一致・部分一致だけを探し、無ければ表記ゆれ候補を探す
            for e in idx:
                s, tag = scorer(e, t, fuzzy)
                if s > 0:
                    scored.append((s, -e["ntok"], tag, e["row"]))
            if scored:
                break
        scored.sort(key=lambda x: (-x[0], -x[1]))
        hits = scored[: a.max]
        print(f"== {t} ==")
        if not hits:
            print("該当なし。SKILL.md の手順 4 に従って用例を確認する。")
            continue
        if all(s < 80 for s, *_ in hits):
            print("（完全な一致はない。以下は表記ゆれ・綴り誤りの候補なので、原文の語と同じ概念か確かめてから使う）")
        for i, (s, _, tag, r) in enumerate(hits, 1):
            print(fmt(i, r, tag))
            used += source_ids(r["出典"])

    seen = [s for i, s in enumerate(used) if s not in used[:i]]
    if seen:
        print("-- 出典 --")
        for s in seen:
            r = srcs.get(s)
            print(f"{s}: {r['文献']} {r['URL']}" if r else f"{s}: （sources.tsv に未登録）")


if __name__ == "__main__":
    main()
