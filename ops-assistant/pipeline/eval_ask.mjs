// Test the combined Ask box: routing, exact figures from data, and rule retrieval.
// Run from the repo root:  node ops-assistant/pipeline/eval_ask.mjs
// Writes ops-assistant/app/data/ask_eval.json (shown on the app's Summary tab).
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const OpsAsk = require('../app/ask.js');

const read = p => JSON.parse(readFileSync(p, 'utf8'));
const ops = read('ops-assistant/app/data/ops_summary.json');
const chunks = read('doc-assistant/app/data/chunks.json');
const records = read('doc-assistant/app/data/extractions.json').records;
const ragEval = read('doc-assistant/app/data/rag_eval.json');
const A = OpsAsk.create({ ops, chunks, records });
const TODAY = '2026-12-03'; // fixed so results don't change with the calendar

const plan = (s, w) => ops.truck_plan[s].weeks.find(x => x.week === w);
const peaks = s => ops.truck_plan[s].weeks.filter(w => w.peak).length;

// Number questions: expected route and the exact figure the answer must contain (from the data).
const DATA = [
  ['How many trucks does Calamba need the week of 14 Dec?', 'data', String(plan('Calamba DC', '2026-12-14').trucks)],
  ['What headcount does Cebu need next week?', 'data', String(plan('Cebu', '2026-11-30').headcount)],
  ['Is Manila North over capacity the week of 28 Dec?', 'data', Math.round(plan('Manila North', '2026-12-28').capacity_use * 100) + '%'],
  ['Which are the peak weeks for Davao?', 'data', `${peaks('Davao')} weeks above 95%`],
  ['How is Bayside Haulage performing?', 'data', Math.round(ops.scorecard['Bayside Haulage'].exception_rate * 100) + '%'],
  ['Should we move trucks away from Bayside at Cebu in peak weeks?', 'data', /move \d+ trucks from Bayside/],
  ['How many delivery receipts will Calamba process next week, and how many hours with AI?', 'data', String(ops.workload['Calamba DC'][0].receipts)],
  ['What is the open backlog in Davao?', 'data', `${(ops.open_items['Davao'] || { review: 0 }).review} awaiting human review`],
  ['How many trucks does Calamba need the week of 15 Mar?', 'data', 'outside the 12-week forecast'],
  ['Can the client still claim for DR-240247, and by when?', 'receipt', 'deadline'],
  ['What should we do about DR-240156?', 'receipt', 'DR-240156'],
];

const rows = [];
for (const [q, kind, want] of DATA) {
  const a = A.ask(q, TODAY), text = a.facts.map(f => f.text).join(' ');
  const routeOk = a.route.kind === kind, answerOk = want instanceof RegExp ? want.test(text) : text.includes(want);
  rows.push({ type: 'data', question: q, expected_route: kind, route: a.route.kind, expected: String(want), routeOk, answerOk, answer: text });
}
// Rule questions (from the RAG test): must not be answered from data alone, and must retrieve the right section.
for (const r of ragEval.rows) {
  const a = A.ask(r.question, TODAY), got = a.passages.slice(0, 3).map(p => p.id);
  rows.push({ type: 'rules', question: r.question, expected_route: 'rules or both', route: a.route.kind, expected: r.expected.join(', '),
    routeOk: a.route.kind !== 'data', answerOk: got.some(g => r.expected.includes(g)), answer: got.join(', ') });
}

const by = t => rows.filter(r => r.type === t);
const share = (xs, k) => xs.filter(x => x[k]).length;
const summary = {
  data: { n: by('data').length, routed: share(by('data'), 'routeOk'), correct: share(by('data'), 'answerOk') },
  rules: { n: by('rules').length, routed: share(by('rules'), 'routeOk'), found_top3: share(by('rules'), 'answerOk') },
  rows,
};
writeFileSync('ops-assistant/app/data/ask_eval.json', JSON.stringify(summary, null, 1));
console.log(`Number questions: routed ${summary.data.routed}/${summary.data.n}, exact figure ${summary.data.correct}/${summary.data.n}`);
console.log(`Rule questions:   routed ${summary.rules.routed}/${summary.rules.n}, right section in top 3 ${summary.rules.found_top3}/${summary.rules.n}`);
for (const r of rows) if (!r.routeOk || !r.answerOk) console.log(`  FAIL [${r.type}] ${r.question}\n       route=${r.route} expected=${r.expected}\n       got: ${r.answer.slice(0, 200)}`);
