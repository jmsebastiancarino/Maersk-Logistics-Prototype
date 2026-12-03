/* One Ask box for the Operations Assistant.
   - Number questions (trucks, headcount, capacity, peaks, hauliers, paperwork) are answered
     from ops_summary.json: exact figures with their source, never guessed.
   - Rule questions go to BM25 search over the SOPs and agreements, answered with citations.
   - A DR number brings in that receipt's extracted record.
   Runs in the browser (demo mode) and in Node (pipeline/eval_ask.mjs). In live mode the page
   sends the same facts and passages to the local server, and Claude writes the answer. */
(function (root) {
  const SITE_ALIASES = { 'Calamba DC': ['calamba', 'laguna', 'optimus'], 'Manila North': ['manila', 'metro manila'],
    'Cebu': ['cebu', 'visayas'], 'Davao': ['davao', 'mindanao'] };
  const HAULIER_ALIASES = { 'Northline Trucking': ['northline'], 'Islas Freight': ['islas'], 'Bayside Haulage': ['bayside'] };
  const MONTHS = { jan: 0, feb: 1, mar: 2, apr: 3, may: 4, jun: 5, jul: 6, aug: 7, sep: 8, oct: 9, nov: 10, dec: 11 };
  const STOP = new Set('a an the of to and or in on for is are be by with at as from that this it its any if within must may will not no per each'.split(' '));
  const tok = t => (t.toLowerCase().match(/[a-z0-9]+/g) || []).filter(w => !STOP.has(w));
  const pct = x => Math.round(x * 100) + '%';
  const fmtWeek = s => new Date(s + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
  const fmtDate = s => new Date(s + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  function addDays(s, n) { const d = new Date(s + 'T00:00:00'); d.setDate(d.getDate() + n);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; }

  const INTENTS = {
    trucks: /\btrucks?\b|truckloads?|dispatch/,
    headcount: /headcount|staff|workers?|people|manpower|crew/,
    capacity: /capacity|over capacity|space|full\b|utili[sz]/,
    peak: /\bpeak|busiest|highest week|crunch/,
    haulier: /haulier|trucker|carrier|on-time|on time|scorecard|unsigned rate|exception rate/,
    plan: /shift|allocat|re-?assign|move (?:trucks|volume)|truck plan|split/,
    workload: /paperwork|receipts? (?:to|per|this|next)|review (?:load|items|hours)|hours|workload|keying|encod/,
    open: /\bopen\b|backlog|pending|outstanding/,
  };
  const RULE_WORDS = /\bsop\b|policy|rule|claim|allowed|\bcan (?:the|we|a|i)\b|must|deadline|sign(?:ature|ed)?\b|guard|typhoon|escalat|liab|penalt|deduction|agreement|contract|what happens|what should|what (?:is|goes) (?:on|in)\b|\bmonthly\b/;

  function create(data) {
    const { ops, chunks, records } = data;
    const weeks = ops.truck_plan['Calamba DC'].weeks.map(w => w.week);

    // ---------- parsing ----------
    const findSites = q => Object.keys(SITE_ALIASES).filter(s => SITE_ALIASES[s].some(a => q.includes(a)));
    const findHauliers = q => Object.keys(HAULIER_ALIASES).filter(h => HAULIER_ALIASES[h].some(a => q.includes(a)));
    function findWeek(q) {
      if (/next week|this coming week/.test(q)) return weeks[0];
      const m = q.match(/(\d{1,2})\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*/) ||
                q.match(/(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s*(\d{1,2})/);
      if (!m) return null;
      const [day, mon] = /\d/.test(m[1]) ? [+m[1], MONTHS[m[2]]] : [+m[2], MONTHS[m[1]]];
      const year = mon >= 10 ? 2026 : 2027;
      const target = new Date(year, mon, day);
      return weeks.find(w => { const s = new Date(w + 'T00:00:00'), e = new Date(s); e.setDate(e.getDate() + 7); return target >= s && target < e; }) || 'outside';
    }

    function route(question) {
      const q = question.toLowerCase();
      const intents = Object.keys(INTENTS).filter(k => INTENTS[k].test(q));
      const drs = (question.toUpperCase().match(/DR-\d{6}/g) || []);
      const sites = findSites(q), hauliers = findHauliers(q);
      if (hauliers.length && !intents.includes('haulier') && !intents.includes('plan') && !RULE_WORDS.test(q)) intents.push('haulier');
      const rules = RULE_WORDS.test(q) || (!intents.length && !drs.length);
      const kind = drs.length ? 'receipt' : intents.length && rules ? 'both' : intents.length ? 'data' : 'rules';
      return { kind, intents, sites, hauliers, week: findWeek(q), drs };
    }

    // ---------- data answers (exact figures) ----------
    const siteWeek = (site, week) => ops.truck_plan[site].weeks.find(w => w.week === week);
    const work = (site, week) => ops.workload[site].find(w => w.week === week);
    function dataFacts(r) {
      const facts = [];
      const sites = r.sites.length ? r.sites : Object.keys(ops.truck_plan);
      const add = (text, source, value) => facts.push({ text, source, value });
      if (r.week === 'outside') { add(`That week is outside the 12-week forecast (${fmtWeek(weeks[0])} to ${fmtWeek(weeks[weeks.length - 1])}).`, 'Forecast'); return facts; }
      const pickWeeks = site => r.week ? [siteWeek(site, r.week)]
        : r.intents.includes('peak') || !r.intents.some(i => ['trucks', 'headcount', 'capacity', 'workload'].includes(i))
          ? ops.truck_plan[site].weeks.filter(w => w.peak) : [ops.truck_plan[site].weeks[0]];

      for (const site of sites) {
        for (const w of pickWeeks(site)) {
          if (!w) continue;
          const src = `Forecast · ${site} · week of ${fmtWeek(w.week)}`;
          if (r.intents.includes('trucks') && !r.intents.includes('plan')) add(`${site} needs about ${w.trucks} outbound trucks the week of ${fmtWeek(w.week)}.`, src, w.trucks);
          if (r.intents.includes('headcount')) add(`${site} needs ${w.headcount} warehouse staff the week of ${fmtWeek(w.week)} (${w.pallet_moves.toLocaleString('en-US')} pallet moves).`, src, w.headcount);
          if (r.intents.includes('capacity')) add(`${site} runs at ${pct(w.capacity_use)} of handling capacity the week of ${fmtWeek(w.week)}${w.capacity_use > ops.assumptions.peak_capacity_threshold ? ', above the 95% limit' : ''}.`, src, Math.round(w.capacity_use * 100));
          if (r.intents.includes('workload')) { const k = work(site, w.week);
            add(`${site} expects ${k.receipts} delivery receipts the week of ${fmtWeek(w.week)}: about ${k.review_items} for human review and ${Math.round(k.expected_exceptions)} exceptions; ${k.ai_assisted_hours} staff hours with AI reading vs ${k.manual_hours} by manual keying.`, `Forecast × paperwork · ${site}`, k.receipts); }
          if (r.intents.includes('plan') && w.note) add(`${site}, week of ${fmtWeek(w.week)} (${w.trucks} trucks): ${w.note.replace(/^Peak week: /, '')}. Plan: ${Object.entries(w.haulier_trucks).map(([h, n]) => `${h} ${n}`).join(', ')} trucks.`, `Truck plan · ${site}`, null);
        }
        if (r.intents.includes('peak') && !r.week) {
          const pk = ops.truck_plan[site].weeks.filter(w => w.peak);
          add(`${site} has ${pk.length} weeks above 95% capacity: ${pk.map(w => fmtWeek(w.week)).join(', ') || 'none'}.`, `Forecast · ${site}`, pk.length);
        }
        if (r.intents.includes('open')) { const o = ops.open_items[site] || { exceptions: 0, review: 0, escalations: 0 };
          add(`${site} has ${o.exceptions} receipts with exceptions, ${o.review} awaiting human review and ${o.escalations} escalations (Nov sample).`, `Paperwork · ${site}`, o.exceptions); }
      }
      if (r.intents.includes('haulier') || (r.intents.includes('plan') && r.hauliers.length)) {
        const hs = r.hauliers.length ? r.hauliers : Object.keys(ops.scorecard);
        const sorted = /worst|best|which haulier|rank/.test(r.q || '') ? hs : hs;
        for (const h of sorted) { const s = ops.scorecard[h];
          add(`${h}: exceptions on ${pct(s.exception_rate)} of ${s.trips} trips, on-time ${pct(s.on_time_rate)}, unsigned ${pct(s.unsigned_rate)}. Action: ${s.action === 'shift' ? 'shift peak-week volume away' : s.action === 'watch' ? 'watch' : 'no action'}${s.flags.length ? ' (' + s.flags.join('; ') + ')' : ''}.`, 'Haulier scorecard · Nov receipts', Math.round(s.exception_rate * 100)); }
      }
      return facts.filter(f => f.source && f.source.startsWith('Haulier')).concat(facts.filter(f => !(f.source && f.source.startsWith('Haulier'))));
    }

    // ---------- rule answers (BM25 over SOP sections) ----------
    const docs = chunks.map(c => tok(c.doc_title + ' ' + c.section + ' ' + c.text)), df = {};
    docs.forEach(d => new Set(d).forEach(w => df[w] = (df[w] || 0) + 1));
    const avg = docs.reduce((a, d) => a + d.length, 0) / docs.length, idf = {};
    for (const w in df) idf[w] = Math.log(1 + (docs.length - df[w] + .5) / (df[w] + .5));
    function search(q, k = 4) {
      const qt = tok(q);
      return docs.map((d, i) => { const tf = {}; d.forEach(w => tf[w] = (tf[w] || 0) + 1);
        const s = qt.reduce((a, w) => a + (idf[w] || 0) * (tf[w] || 0) * 2.4 / ((tf[w] || 0) + 1.4 * (.25 + .75 * d.length / avg)), 0);
        return { ...chunks[i], score: s }; }).filter(c => c.score > 0).sort((a, b) => b.score - a.score).slice(0, k);
    }
    function receiptFacts(r, today) {
      const out = [];
      for (const id of r.drs) {
        const rec = records.find(x => x.dr_number === id);
        if (!rec) { out.push({ text: `${id} is not in the receipts on file.`, source: 'Paperwork' }); continue; }
        const L = { shortage: 'a shortage', damage: 'damage', late: 'a late delivery', unsigned: 'no signature' };
        const ex = rec.exceptions.map(e => L[e]);
        const exc = ex.length ? (ex.length > 1 ? ex.slice(0, -1).join(', ') + ' and ' + ex[ex.length - 1] : ex[0]) : 'no exceptions';
        out.push({ text: `${id} (${rec.client}, ${rec.origin_site}, ${rec.haulier}, delivered ${fmtDate(rec.delivery_date)}) shows ${exc}${rec.notes.length ? ': ' + rec.notes.join('; ') : ''}.`, source: `Receipt ${id}` });
        const doc = { 'Luntian Foods': 'CSA-LUNTIAN', 'MediLuz Pharma': 'CSA-MEDILUZ' }[rec.client];
        const claim = doc && chunks.find(c => c.doc === doc && /claim/i.test(c.section));
        const m = claim && claim.text.match(/within (\d+) calendar days/);
        if (m && rec.exceptions.some(e => e === 'shortage' || e === 'damage')) {
          const due = addDays(rec.delivery_date, +m[1]);
          out.push({ text: `${rec.client} can claim within ${m[1]} calendar days, so the deadline is ${fmtDate(due)}. ${due < today ? 'That deadline has passed; a late claim needs the Operations Supervisor.' : 'The claim window is still open.'}`, source: claim.id });
        } else if (rec.exceptions.length && !doc) {
          out.push({ text: `No client agreement on file for ${rec.client}; the standard SOP applies: report shortage or damage to the account coordinator within 24 hours.`, source: 'SOP-DEL-01 §3' });
        }
        if (rec.exceptions.includes('unsigned')) out.push(rec.client === 'MediLuz Pharma'
          ? { text: 'MediLuz requires a licensed pharmacist or authorised receiver to sign; report the unsigned delivery to the client within 24 hours.', source: 'CSA-MEDILUZ §4' }
          : { text: 'An unsigned DR is not valid proof of delivery; get written confirmation from the consignee within 2 working days.', source: 'SOP-DEL-01 §6' });
        if (rec.escalate) out.push({ text: `${rec.affected_pct}% of the shipped quantity is affected, above 10%, so escalate to the Operations Supervisor.`, source: 'SOP-DEL-01 §7' });
      }
      return out;
    }
    function ruleFact(q, passages) {
      const p = passages[0]; if (!p) return [];
      const qt = new Set(tok(q));
      const best = p.text.split(/(?<=\.)\s+/).map(s => ({ s, n: tok(s).filter(w => qt.has(w)).length }))
        .sort((a, b) => b.n - a.n).slice(0, 2).map(x => x.s).join(' ');
      return [{ text: best, source: p.id }];
    }

    function ask(question, today) {
      today = today || new Date().toLocaleDateString('en-CA');
      const r = route(question); r.q = question.toLowerCase();
      const passages = r.kind === 'data' ? [] : search(question);
      let facts = [];
      if (r.kind === 'receipt') facts = receiptFacts(r, today);
      if (r.kind === 'data' || r.kind === 'both' || (r.kind === 'receipt' && r.intents.length)) facts = facts.concat(dataFacts(r));
      if ((r.kind === 'rules' || r.kind === 'both') && passages.length) facts = facts.concat(ruleFact(question, passages));
      if (!facts.length) facts.push({ text: "I couldn't find this in the forecast, receipts or SOPs. Ask the Operations Supervisor.", source: null });
      return { route: r, facts, passages };
    }

    return { ask, route, search, weeks };
  }

  const API = { create };
  if (typeof module !== 'undefined' && module.exports) module.exports = API; else root.OpsAsk = API;
})(this);
