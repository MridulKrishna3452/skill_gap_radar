"""Build a self-contained HTML page for grading matching relevance (0-3 per posting).

    python data/eval_sets/make_match_labeller.py data/eval_sets/matching_v1.pool.jsonl

Input: the output of `python -m app.cli export-match-pool` (optionally with draft grades in
each line's "grades" and "draft_by"). Writes match_labeller.html next to it. The page shows
the resume's extracted summary (skills and sections only, never its text) and the candidate
postings in a shuffled order without any scores, so grades are not anchored on the ranking.
"Download JSONL" writes the relevance set read by `python -m app.cli eval-matching`.

The second, independent evaluation uses its own page and file name, and nothing is
pre-selected:

    python data/eval_sets/make_match_labeller.py data/eval_sets/matching_v2.pool.jsonl \
        --out match_labeller_v2.html --download matching_v2.jsonl --blind

Grades: 3 strong fit, 2 reasonable fit, 1 weak fit, 0 not relevant.
"""

import argparse
import json
from pathlib import Path

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Match Relevance Grader</title>
<style>
:root{--bg:#fafaf9;--fg:#1c1917;--muted:#6b645f;--card:#fff;--line:#e7e5e4;--acc:#2563eb;--on:#dbeafe;--ok:#15803d}
@media (prefers-color-scheme:dark){:root{--bg:#1c1917;--fg:#f5f5f4;--muted:#a8a29e;--card:#292524;--line:#44403c;--acc:#60a5fa;--on:#1e3a5f;--ok:#4ade80}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,sans-serif}
header{position:sticky;top:0;z-index:2;background:var(--bg);display:flex;gap:8px 12px;align-items:center;flex-wrap:wrap;padding:10px 16px;border-bottom:1px solid var(--line)}
button,input,select{font:inherit}button{padding:6px 12px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg);cursor:pointer;min-height:34px}
button.primary{background:var(--acc);color:#fff;border-color:var(--acc)}:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
input[type=text],select{padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg)}
main{padding:16px;display:grid;gap:12px;max-width:1100px;margin:0 auto}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.muted{color:var(--muted);font-size:13px}.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.chip{padding:2px 9px;border-radius:999px;border:1px solid var(--line);font-size:12px}
.grades{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px}.grades button[aria-pressed=true]{background:var(--on);border-color:var(--acc)}
.desc{white-space:pre-wrap;max-height:9em;overflow:auto;margin-top:6px;font-size:14px}
.done{color:var(--ok);font-weight:600}.changed{color:var(--acc);font-weight:600}
.badge{margin-left:8px;padding:1px 8px;border:1px solid var(--line);border-radius:999px;font-size:12px;color:var(--muted)}
.note{margin-top:6px;padding:4px 8px;border-left:3px solid #ca8a04;font-size:13px;color:var(--muted)}
</style></head><body>
<header>
  <strong>Match relevance</strong>
  <label class="muted">Resume <select id="query"></select></label>
  <span id="progress" class="muted" aria-live="polite"></span>
  <label class="muted">Initials <input id="who" type="text" size="6" autocomplete="off"></label>
  <button class="primary" id="download">Download JSONL</button>
</header>
<main>
  <section class="card" id="resume"></section>
  <div id="list"></div>
  <p class="muted">3 strong fit · 2 reasonable · 1 weak · 0 not relevant. Judge the fit for this student as a whole (skills, level, field), not the wording. Keys: focus a posting, then 0-3.</p>
</main>
<script>
const QUERIES = __QUERIES__;
const KEY = "match-labeller:" + __NAME__;
let state = {q: 0, who: "", grades: {}};
try { state = Object.assign(state, JSON.parse(localStorage.getItem(KEY) || "{}")); } catch (e) {}
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} };
const $ = id => document.getElementById(id);
const gradesOf = q => state.grades[q.query_id] || (state.grades[q.query_id] = Object.assign({}, q.grades || {}));
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
function render() {
  const q = QUERIES[state.q]; const g = gradesOf(q);
  const graded = q.candidates.filter(c => g[c.posting_id] != null).length;
  $("progress").textContent = `${graded} / ${q.candidates.length} graded` + (q.draft_by ? ` · draft by ${q.draft_by}` : "");
  $("who").value = state.who;
  const r = $("resume"); r.innerHTML = "";
  r.append(el("div", "muted", `${q.query_id} · resume summary (no text, no contact details)`));
  const s = el("div", "chips"); (q.resume.skills || []).forEach(x => s.append(el("span", "chip", x))); r.append(s);
  r.append(el("div", "muted", "Sections: " + (q.resume.sections || []).join(", ")));
  const list = $("list"); list.innerHTML = "";
  q.candidates.forEach((c, i) => {
    const card = el("article", "card"); card.tabIndex = 0;
    const head = el("div"); head.append(el("strong", null, `${i + 1}. ${c.title}`));
    if (c.location) head.append(el("span", "muted", `  ·  ${c.location}`));
    if (c.in_original) head.append(el("span", "badge", "also in the first evaluation"));
    if (g[c.posting_id] != null) head.append(el("span", "done", `  ✓ ${g[c.posting_id]}`));
    const draft = (q.grades || {})[c.posting_id];
    if (draft != null && g[c.posting_id] !== draft) head.append(el("span", "changed", `  changed from draft ${draft}`));
    card.append(head);
    const note = (q.notes || {})[c.posting_id];
    if (note) card.append(el("div", "note", `Draft note: ${note}`));
    const chips = el("div", "chips"); c.skills.forEach(x => chips.append(el("span", "chip", x))); card.append(chips);
    card.append(el("div", "desc", c.description));
    const row = el("div", "grades");
    [3, 2, 1, 0].forEach(v => { const b = el("button", null, ["not relevant", "weak", "reasonable", "strong"][v] + ` (${v})`);
      b.setAttribute("aria-pressed", String(g[c.posting_id] === v));
      b.onclick = () => { g[c.posting_id] = v; save(); render(); }; row.append(b); });
    card.append(row);
    card.onkeydown = e => { if (["0","1","2","3"].includes(e.key)) { g[c.posting_id] = +e.key; save(); render(); } };
    list.append(card);
  });
}
QUERIES.forEach((q, i) => { const o = el("option", null, `${q.query_id} (${q.candidates.length})`); o.value = i; $("query").append(o); });
$("query").value = state.q; $("query").onchange = e => { state.q = +e.target.value; save(); render(); window.scrollTo(0, 0); };
$("who").oninput = e => { state.who = e.target.value.trim(); save(); };
$("download").onclick = () => {
  if (!state.who) { alert("Enter your initials first."); return; }
  const missing = QUERIES.reduce((n, q) => n + q.candidates.filter(c => gradesOf(q)[c.posting_id] == null).length, 0);
  if (missing && !confirm(`${missing} postings are not graded (they count as 0). Download anyway?`)) return;
  const today = new Date().toISOString().slice(0, 10);
  const lines = QUERIES.map(q => JSON.stringify({query_id: q.query_id, resume_id: q.resume_id, grades: gradesOf(q),
    labelled_by: q.draft_by ? `${q.draft_by} (draft), reviewed by ${state.who}` : state.who, labelled_at: today}));
  const blob = new Blob([lines.join("\n") + "\n"], {type: "application/jsonl"});
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = __DOWNLOAD__; a.click();
};
render();
</script></body></html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pool")
    parser.add_argument("--out", default="match_labeller.html", help="page name, next to the pool")
    parser.add_argument("--download", default="matching_v1.jsonl", help="downloaded file name")
    parser.add_argument(
        "--blind",
        action="store_true",
        help="independent grading: refuse pools carrying grades, drafts or notes",
    )
    args = parser.parse_args()
    src = Path(args.pool)
    queries = [
        json.loads(line)
        for line in src.read_text(encoding="utf-8").splitlines()
        if line
    ]
    ids = [q["query_id"] for q in queries]
    if len(ids) != len(set(ids)):
        raise SystemExit(f"Duplicate query ids in {src.name}")
    for q in queries:
        if args.blind and (q.get("grades") or q.get("notes") or q.get("draft_by")):
            raise SystemExit(f"{q['query_id']}: --blind, but the pool carries grades or drafts")
        q["grades"] = {str(k): v for k, v in (q.get("grades") or {}).items()}
    out = src.with_name(args.out)
    if out.resolve() == src.resolve():
        raise SystemExit("--out would overwrite the pool")
    html = (
        PAGE.replace("__QUERIES__", json.dumps(queries).replace("</", "<\\/"))
        .replace("__NAME__", json.dumps(src.stem))
        .replace("__DOWNLOAD__", json.dumps(args.download))
    )
    out.write_text(html, encoding="utf-8")
    print(f"Wrote {out} ({len(queries)} queries; downloads {args.download})")


if __name__ == "__main__":
    main()
