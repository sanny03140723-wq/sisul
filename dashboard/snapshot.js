/* Offline preview: answers the dashboard's /api calls from data frozen at build time.
 *
 * A line-by-line port of opinion/monitor.py (build, posts) over the rows that
 * scripts/build_snapshot.py embeds as window.OPINION_SNAPSHOT_DATA. Keep the two in step:
 * tests/test_snapshot.py runs both on the same archive and compares the results. */
(function (root) {
  'use strict';
  const OPINION = ['positive', 'negative', 'neutral', 'mixed'];
  const RELEVANT = [...OPINION, 'held'];
  const FILTERED = ['negative', 'mixed'];
  const CHANNELS = ['news', 'blog', 'cafe'];
  const THIN = 5, ALERT_MIN = 5, ALERT_RATIO = 2.0, MAX_SPAN = 92;
  const STRONG = ['침수', '의회', '운영의 문제', '이용자가 겪은', '결함', '정체·병목'];
  const TYPE_RULES = [['침수', '침수·범람'], ['의회', '의회·감사 지적'], ['운영의 문제', '운영 문제 보도'],
    ['이용자가 겪은', '이용 불편'], ['결함', '시설 결함'], ['정체', '정체·병목']];

  /* ---------- Python semantics ---------- */
  const DAY = 864e5;
  const toDay = s => Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10));
  const iso = t => new Date(t).toISOString().slice(0, 10);
  const addDays = (s, n) => iso(toDay(s) + n * DAY);
  const span = (a, b) => Math.round((toDay(b) - toDay(a)) / DAY);       // days from a to b
  const minS = (a, b) => (a < b ? a : b);
  const cp = (s, n) => Array.from(s || '').slice(0, n).join('');          // str[:n] by code point
  function roundEven(v) {                                                 // round(v)
    const f = Math.floor(v), d = v - f;
    return d > 0.5 ? f + 1 : d < 0.5 ? f : (f % 2 === 0 ? f : f + 1);
  }
  function round1(x) {                                                    // round(x, 1)
    if (Number.isInteger(x * 4) && Math.abs((x * 10) % 1) === 0.5) return roundEven(x * 10) / 10;
    return Number(x.toFixed(1));
  }
  class Counter extends Map {
    inc(k, n = 1) { this.set(k, (this.get(k) || 0) + n); return this; }
    n(k) { return this.get(k) || 0; }
    update(keys) { for (const k of keys) this.inc(k); return this; }
    mostCommon(limit) {                                                   // stable, like Python
      const out = [...this.entries()].sort((a, b) => b[1] - a[1]);
      return limit === undefined ? out : out.slice(0, limit);
    }
  }
  const sorted = set => Array.from(set).sort();
  const fold = t => (t || '').replace(/\s+/g, '').toLowerCase();             // monitor.fold
  const issueType = (reason, aspect, ch) => {                              // monitor.issue_type
    const rule = TYPE_RULES.find(([k]) => (reason || '').includes(k));
    return (rule && rule[1]) || aspect || (ch !== 'news' ? '이용 후기' : '보도 속 평가');
  };
  const weekday = s => (new Date(toDay(s)).getUTCDay() + 6) % 7;

  class ApiError extends Error {}

  function make(S) {
    const catalog = new Map(S.catalog.map(f => [f.id, f]));
    const divisions = new Map(S.divisions);
    const meta = S.meta;

    function period(days, start, end) {
      const reference = S.reference;
      if (start || end) {
        let last = end ? minS(end, reference) : reference;
        let first = start ? minS(start, reference) : last;
        if (first > last) [first, last] = [last, first];
        const lim = addDays(last, -(MAX_SPAN - 1));
        if (first < lim) first = lim;
        return [first, last, true];
      }
      days = Math.max(1, Math.min(days, 60));
      return [addDays(reference, -(days - 1)), reference, false];
    }

    const trusted = r => r.tr;
    function confidentRows(rows, confident) {
      return rows.map(r => (confident && FILTERED.includes(r.s) && !r.rv && !trusted(r)) ? {...r, s: 'held'} : r);
    }
    function summary(c) {
      const pos = c.n('positive'), neg = c.n('negative');
      return {relevant: RELEVANT.reduce((a, s) => a + c.n(s), 0), positive: pos, negative: neg,
              neutral: c.n('neutral'), mixed: c.n('mixed'),
              index: pos + neg >= THIN ? roundEven(100 * (pos - neg) / (pos + neg)) : null};
    }
    const sumCounters = list => list.reduce((acc, c) => { for (const [k, v] of c) acc.inc(k, v); return acc; }, new Counter());
    const byDateDesc = (a, b) => (a.d < b.d ? 1 : a.d > b.d ? -1 : a.o < b.o ? 1 : a.o > b.o ? -1
      : a.u < b.u ? -1 : a.u > b.u ? 1 : a.f < b.f ? -1 : a.f > b.f ? 1 : 0);

    function build({days = 14, facility = null, division = null, channel = null, start = null, end = null, confident = true}) {
      if (division && !divisions.has(division)) throw new ApiError(division);
      if (channel && !CHANNELS.includes(channel)) throw new ApiError(channel);
      const scopeIds = facility ? new Set([facility]) : division ? new Set(divisions.get(division)) : null;
      const inScope = f => scopeIds === null || scopeIds.has(f);
      let custom;
      [start, end, custom] = period(days, start, end);
      days = span(start, end) + 1;
      const prevStart = addDays(start, -days);
      const trendStart = minS(start, addDays(end, -6));
      const lo = addDays(minS(prevStart, trendStart), -7);
      const raw = S.rows.filter(r => r.d >= lo && r.d <= end && RELEVANT.includes(r.s));
      const allRows = confidentRows(raw, confident);
      const rows = allRows.filter(r => !channel || r.ch === channel);
      const alertRows = (confident ? allRows : confidentRows(raw, true)).filter(r => !channel || r.ch === channel);
      const cafe = (channel === null || channel === 'cafe') ? S.cafe : {};
      const scoped = S.rows.filter(r => r.d >= start && r.d <= end && ['negative', 'positive', 'mixed'].includes(r.s)
        && (scopeIds === null || scopeIds.has(r.f)) && (!channel || r.ch === channel)).sort(byDateDesc);
      const keep = r => !confident || !FILTERED.includes(r.s) || r.rv || trusted(r);
      const feedRows = scoped.slice(0, 400).filter(keep);
      const textRows = scoped.filter(keep);

      const dates = [];
      for (let d = trendStart; d <= end; d = addDays(d, 1)) dates.push(d);
      const inPeriod = d => start <= d && d <= end;
      const inPrev = d => prevStart <= d && d < start;

      const daily = new Counter();
      for (const r of rows) daily.inc(`${r.f}|${r.d}|${r.s}`);
      const perFac = new Map(), prevFac = new Map();
      for (const id of catalog.keys()) { perFac.set(id, new Counter()); prevFac.set(id, new Counter()); }
      const trend = new Map(dates.map(d => [d, new Counter()]));
      const channels = new Map(CHANNELS.map(c => [c, new Counter()]));
      for (const r of allRows) if (inPeriod(r.d) && inScope(r.f)) channels.get(r.ch).inc(r.s);
      for (const r of rows) {
        if (trend.has(r.d) && inScope(r.f)) trend.get(r.d).inc(r.s);
        if (inPeriod(r.d)) perFac.get(r.f).inc(r.s);
        else if (inPrev(r.d)) prevFac.get(r.f).inc(r.s);
      }

      const dailyAlert = new Counter();
      for (const r of alertRows) dailyAlert.inc(`${r.f}|${r.d}|${r.s}`);
      let alerts = [];
      const history = [1, 2, 3, 4, 5, 6, 7].map(i => addDays(end, -i));
      for (const [fid, fac] of catalog) {
        const today = dailyAlert.n(`${fid}|${end}|negative`);
        const avg7 = history.reduce((a, d) => a + dailyAlert.n(`${fid}|${d}|negative`), 0) / 7;
        if (today >= ALERT_MIN && today >= ALERT_RATIO * Math.max(avg7, 0.5))
          alerts.push({id: fid, name: fac.name, today, avg7: round1(avg7), ratio: round1(today / Math.max(avg7, 0.5))});
      }
      const alerted = new Set(alerts.map(a => a.id));

      const divs = [];
      for (const [name, ids] of S.divisions) {
        const items = ids.map(fid => {
          const s = summary(perFac.get(fid));
          return Object.assign(s, {id: fid, name: catalog.get(fid).name, cafe: cafe[fid] || 0,
            thin: s.positive + s.negative < THIN, alert: alerted.has(fid), prev: summary(prevFac.get(fid)),
            spark: dates.map(d => daily.n(`${fid}|${d}|negative`))});
        });
        divs.push({name, items, ...summary(sumCounters(ids.map(i => perFac.get(i))))});
      }
      const kpi = summary(sumCounters([...perFac].filter(([f]) => inScope(f)).map(([, c]) => c)));
      kpi.prev = summary(sumCounters([...prevFac].filter(([f]) => inScope(f)).map(([, c]) => c)));
      kpi.alerts = alerts.length;

      const negWords = new Counter(), posWords = new Counter();
      const posts = [], counted = new Set();
      for (const r of textRows) {
        const words = r.tk || [];
        const key = r.k + '|' + r.s;
        if (!counted.has(key)) {
          counted.add(key);
          if (r.s === 'negative') negWords.update(words);
          else if (r.s === 'positive') posWords.update(words);
        }
        posts.push([r, new Set(words)]);
      }

      const item = r => ({facility: r.fn, facility_id: r.f, channel: r.ch, date: r.d, title: r.t, snippet: cp(r.sn, 180),
        url: r.u, status: r.s, evidence: cp(r.ev, 90), reason: r.re || ''});
      const rank = {news: 0, cafe: 1, blog: 2};
      const issues = feedRows.filter(r => r.s === 'negative').map(item)
        .map((p, i) => [p, i]).sort(([a, i], [b, j]) => ((rank[a.channel] ?? 3) - (rank[b.channel] ?? 3))
          || (!STRONG.some(k => a.reason.includes(k)) - !STRONG.some(k => b.reason.includes(k))) || i - j)
        .map(([p]) => p).slice(0, 40);
      const named = p => { const f = catalog.get(p.facility_id); return [f.name, ...f.aliases, ...f.match_names].some(n => p.evidence.includes(n)); };
      const praise = feedRows.filter(r => r.s === 'positive' || r.s === 'mixed').map(item)
        .map((p, i) => [p, i]).sort(([a, i], [b, j]) => (!named(a) - !named(b)) || i - j).map(([p]) => p).slice(0, 20);

      const out = {
        empty: false, ...meta, source: S.source, days, start, end, confident, custom,
        reference: S.reference, earliest: S.earliest, max_span: MAX_SPAN, partial_day: S.partial,
        facility: facility ? {id: facility, name: catalog.get(facility).name} : null,
        division: (facility || division) ? (division || (S.divisions.find(([, ids]) => ids.includes(facility)) || [null])[0]) : null,
        channel, scope_ids: scopeIds ? sorted(scopeIds) : null,
        kpi,
        trend: dates.map(d => ({date: d, ...summary(trend.get(d))})),
        channels: Object.fromEntries(CHANNELS.map(c => [c, summary(channels.get(c))])),
        divisions: divs, alerts: alerts.map((a, i) => [a, i]).sort(([a, i], [b, j]) => (b.ratio - a.ratio) || i - j).map(([a]) => a),
        keywords: {negative: negWords.mostCommon(24), positive: posWords.mostCommon(24)},
        network: network(posts), types: types(posts), heat: heat(daily, start, end, scopeIds),
        weekday: weekdays(rows, start, end, inScope), bump: bump(posts, start, end), timeline: timeline(posts),
        issues, praise,
        cafe_total: Object.entries(cafe).reduce((a, [f, n]) => a + (inScope(f) ? n : 0), 0),
        rules: {thin: THIN, alert_min: ALERT_MIN, alert_ratio: ALERT_RATIO},
      };
      return out;
    }

    function network(posts, words = 34, links = 80) {
      const df = new Counter(), neg = new Counter(), seen = new Map();
      for (const [r, ws] of posts) {
        if (!seen.has(r.k)) seen.set(r.k, [new Set(), false]);
        const s = seen.get(r.k);
        for (const w of ws) s[0].add(w);
        s[1] = s[1] || r.s === 'negative';
      }
      for (const [ws, negative] of seen.values()) {
        df.update(sorted(ws));
        if (negative) neg.update(sorted(ws));
      }
      const top = df.mostCommon(words).filter(([, n]) => n >= 2).map(([w]) => w);
      const keepSet = new Set(top);
      const pairs = new Counter(), facLinks = new Counter(), facCount = new Counter();
      for (const [ws] of seen.values()) {
        const found = sorted([...ws].filter(w => keepSet.has(w)));
        for (let i = 0; i < found.length; i++) for (const b of found.slice(i + 1)) pairs.inc(found[i] + '\u0000' + b);
      }
      for (const [r, ws] of posts) {
        const found = [...ws].filter(w => keepSet.has(w));
        for (const a of found) facLinks.inc(r.f + '\u0000' + a);
        if (found.length) facCount.inc(r.f);
      }
      const facilities = facCount.mostCommon(8).map(([f]) => f);
      const nodes = top.map(w => ({id: w, kind: 'word', n: df.n(w), neg: neg.n(w)}))
        .concat(facilities.map(f => ({id: 'fac:' + f, kind: 'facility', label: catalog.get(f).name, n: facCount.n(f)})));
      const edges = pairs.mostCommon(links).filter(([, n]) => n >= 2).map(([k, n]) => { const [a, b] = k.split('\u0000'); return {source: a, target: b, n}; });
      for (const f of facilities) {
        const best = [...facLinks].map(([k, n]) => [k.split('\u0000'), n]).filter(([[fid]]) => fid === f)
          .map(([[, w], n]) => [n, w]).sort((x, y) => (y[0] - x[0]) || (y[1] > x[1] ? 1 : y[1] < x[1] ? -1 : 0)).slice(0, 4);
        for (const [n, w] of best) if (n >= 2) edges.push({source: 'fac:' + f, target: w, n});
      }
      return {nodes, edges};
    }

    function types(posts) {
      const out = {negative: new Counter(), positive: new Counter()};
      for (const [r] of posts) {
        if (!(r.s in out)) continue;
        out[r.s].inc(issueType(r.re, r.as, r.ch));
      }
      return {negative: out.negative.mostCommon(), positive: out.positive.mostCommon()};
    }

    function heat(daily, start, end, scopeIds, limit = 14) {
      const dates = [];
      for (let d = start; d <= end; d = addDays(d, 1)) dates.push(d);
      let ids = [...catalog.keys()].filter(f => scopeIds === null || scopeIds.has(f));
      const volume = new Map(ids.map(f => [f, dates.reduce((a, d) => a + daily.n(`${f}|${d}|positive`) + daily.n(`${f}|${d}|negative`), 0)]));
      ids = ids.map((f, i) => [f, i]).sort(([a, i], [b, j]) => (volume.get(b) - volume.get(a)) || i - j).map(([f]) => f)
        .filter(f => volume.get(f)).slice(0, limit);
      return {dates, rows: ids.map(f => ({id: f, name: catalog.get(f).name,
        cells: dates.map(d => [daily.n(`${f}|${d}|negative`), daily.n(`${f}|${d}|positive`)])}))};
    }

    function weekdays(rows, start, end, inScope) {
      const out = {};
      for (const r of rows) {
        if (!(start <= r.d && r.d <= end) || !inScope(r.f)) continue;
        const cell = (out[r.ch] = out[r.ch] || Array.from({length: 7}, () => [0, 0]))[weekday(r.d)];
        cell[0] += 1;
        cell[1] += r.s === 'negative' ? 1 : 0;
      }
      return out;
    }

    function bump(posts, start, end, words = 8, buckets = 6) {
      const n = span(start, end) + 1;
      const k = Math.min(buckets, Math.max(3, Math.floor(n / 5)));
      if (n < 7) return {buckets: [], ranges: [], words: []};
      const edges = Array.from({length: k + 1}, (_, i) => addDays(start, roundEven(i * n / k)));
      const slices = Array.from({length: k}, () => new Counter());
      const total = new Counter();
      for (const [r, ws] of posts) {
        if (r.s !== 'negative') continue;
        let i = 0;
        while (i < k && !(r.d < edges[i + 1])) i++;
        if (i === k) i = k - 1;
        slices[i].update(sorted(ws));
        total.update(sorted(ws));
      }
      const lead = total.mostCommon(words).map(([w]) => w);
      const md = s => `${+s.slice(5, 7)}/${+s.slice(8, 10)}`;
      const labels = edges.slice(0, -1).map((a, i) => { const last = addDays(edges[i + 1], -1); return last <= a ? md(a) : `${md(a)}–${md(last)}`; });
      const ranges = edges.slice(0, -1).map((a, i) => { const last = addDays(edges[i + 1], -1); return [a, last > a ? last : a]; });
      const ranks = slices.map(c => {
        const order = lead.map((w, i) => [w, i]).sort(([a, i], [b, j]) => (c.n(b) - c.n(a)) || i - j).map(([w]) => w);
        return Object.fromEntries(lead.map(w => [w, c.n(w) ? order.indexOf(w) + 1 : null]));
      });
      return {buckets: labels, ranges, words: lead.map(w => ({word: w, total: total.n(w), ranks: ranks.map(r => r[w]), counts: slices.map(c => c.n(w))}))};
    }

    function timeline(posts, limit = 360) {
      const rank = {news: 2, cafe: 1, blog: 0};
      return posts.map((p, i) => [p, i]).sort(([[a], i], [[b], j]) =>
        (a.d < b.d ? 1 : a.d > b.d ? -1 : 0) || ((rank[b.ch] || 0) - (rank[a.ch] || 0)) || i - j)
        .slice(0, limit).map(([[r]]) => ({date: r.d, status: r.s, channel: r.ch, facility: r.fn, title: cp(r.t, 90),
          url: r.u, evidence: cp(r.ev, 80)}));
    }

    function posts({days = 14, facility = null, status = null, channel = null, page = 1, size = 30,
                    division = null, start = null, end = null, confident = false, q = null, by = null, weekday: wd = null, kind = null}) {
      page = Math.max(1, page); size = Math.max(10, Math.min(size, 100));
      [start, end] = period(days, start, end);
      days = span(start, end) + 1;
      const ids = facility ? null : division ? new Set(divisions.get(division)) : null;
      const base = S.rows.filter(r => r.d >= start && r.d <= end && OPINION.includes(r.s)
        && (!facility || r.f === facility) && (!ids || ids.has(r.f)) && (!channel || r.ch === channel)
        && (!confident || r.rv || r.tp)
        && (by === 'word' ? !(q || '').trim() || (r.tk || []).includes(q.trim()) : !fold(q) || fold(r.t + ' ' + r.sn).includes(fold(q)))
        && (wd === null || weekday(r.d) === wd) && (!kind || issueType(r.re, r.as, r.ch) === kind));
      const counts = {};
      for (const r of base) counts[r.s] = (counts[r.s] || 0) + 1;
      const chosen = (status ? base.filter(r => r.s === status) : base).slice().sort(byDateDesc);
      const rows = chosen.slice((page - 1) * size, page * size).map(r => ({facility: r.fn, facility_id: r.f, channel: r.ch,
        date: r.d, title: r.t, snippet: cp(r.sn, 220), url: r.u, status: r.s, evidence: cp(r.ev, 120), reason: r.re || '',
        key: r.k, judged: r.j, reviewed: !!r.rv, confidence: r.rv ? null : r.ti}));
      return {empty: false, start, end, days, page, size, total: chosen.length, counts, rows, ...meta};
    }

    /* ---------- the HTTP layer of opinion/server.py ---------- */
    const facilityIds = new Set(S.catalog.map(f => f.id));
    const isDate = v => /^\d{4}-\d{2}-\d{2}$/.test(v) && iso(toDay(v)) === v;
    function integer(v, fallback) {
      if (v === null || v === '') return fallback;
      if (!/^\s*[-+]?\d+\s*$/.test(v)) throw new ApiError('조회 조건 형식 오류');
      return parseInt(v, 10);
    }
    function dates(q) {
      const out = [];
      for (const k of ['start', 'end']) { const v = q.get(k) || null; if (v && !isDate(v)) throw new ApiError('조회 조건 형식 오류'); out.push(v); }
      return out;
    }
    function answer(path, q) {
      const pick = k => q.get(k) || null;
      const check = (facility, division) => {
        if (facility && !facilityIds.has(facility)) throw new ApiError('등록된 시설·사업을 선택하세요.');
        if (division && !divisions.has(division)) throw new ApiError('사업 분야를 확인하세요.');
      };
      if (path === '/api/monitor') {
        const days = integer(q.has('days') ? q.get('days') : '14', 14);
        const facility = pick('facility'), division = pick('division'), channel = pick('channel');
        check(facility, division);
        if (channel && !CHANNELS.includes(channel)) throw new ApiError('채널을 확인하세요.');
        const [start, end] = dates(q);
        return build({days, facility, division, channel, start, end, confident: (q.has('confident') ? q.get('confident') : '1') !== '0'});
      }
      if (path === '/api/monitor/posts') {
        const facility = pick('facility'), division = pick('division'), status = pick('status'), channel = pick('channel');
        check(facility, division);
        if (status && !OPINION.includes(status)) throw new ApiError('판정 상태를 확인하세요.');
        if (channel && !['blog', 'cafe', 'news'].includes(channel)) throw new ApiError('채널을 확인하세요.');
        const [start, end] = dates(q);
        const text = pick('q'), by = pick('by'), kind = pick('type'), wd = pick('weekday');
        if (text && Array.from(text).length > 40) throw new ApiError('검색어는 40자까지 입력할 수 있습니다.');
        if (by && by !== 'word') throw new ApiError('검색 범위를 확인하세요.');
        if (kind && Array.from(kind).length > 40) throw new ApiError('이슈 유형을 확인하세요.');
        if (wd !== null && !['0', '1', '2', '3', '4', '5', '6'].includes(wd)) throw new ApiError('요일을 확인하세요.');
        return posts({days: integer(pick('days'), 14), facility, status, channel, page: integer(pick('page'), 1),
                      division, start, end, confident: pick('confident') === '1', q: text, by, kind,
                      weekday: wd === null ? null : +wd});
      }
      if (path === '/api/monitor/stamp') return {last_collected_at: meta.last_collected_at};
      if (path === '/api/facilities') return {facilities: S.facilities};
      return null;
    }
    return {build, posts, answer};
  }

  root.OpinionSnapshot = {make, ApiError};

  /* ---------- browser wiring ---------- */
  if (typeof window === 'undefined' || !window.OPINION_SNAPSHOT_DATA) return;
  const S = window.OPINION_SNAPSHOT_DATA;
  const api = make(S);
  window.OPINION_SNAPSHOT = true;
  // One file holds both views: "/monitor?x" -> "this.html?x", "/monitor/posts?x" -> "this.html?view=posts&x".
  const here = location.pathname.split('/').pop();
  const local = url => {
    if (typeof url !== 'string' || !url.startsWith('/monitor')) return url;
    const [path, query] = url.split('?');
    const q = new URLSearchParams(query || '');
    q.delete('view');
    if (path === '/monitor/posts') q.set('view', 'posts');
    const s = q.toString();
    return here + (s ? '?' + s : '');
  };
  const json = (status, body) => new Response(JSON.stringify(body), {status, headers: {'Content-Type': 'application/json'}});
  const realFetch = window.fetch ? window.fetch.bind(window) : null;
  window.fetch = async (input, init) => {
    const url = typeof input === 'string' ? input : input.url;
    if (url.startsWith('/api/')) {
      if (init && init.method && init.method !== 'GET') return json(403, {error: '미리보기에서는 판정을 고칠 수 없습니다.'});
      const [path, query] = url.split('?');
      try {
        const body = api.answer(path, new URLSearchParams(query || ''));
        return body === null ? json(404, {error: '페이지를 찾을 수 없습니다.'}) : json(200, body);
      } catch (err) {
        return json(400, {error: err instanceof ApiError ? err.message : '조회 조건 형식 오류'});
      }
    }
    return realFetch(input, init);
  };
  const replace = history.replaceState.bind(history);
  history.replaceState = (state, title, url) => { try { replace(state, title, local(url)); } catch { /* file:// may refuse */ } };
  // Links the pages set to server paths open the sibling preview file instead.
  const fix = a => { const h = a.getAttribute('href'); if (h && h.startsWith('/monitor')) a.setAttribute('href', local(h)); };
  new MutationObserver(ms => { for (const m of ms) { if (m.type === 'attributes') fix(m.target); else m.addedNodes.forEach(n => n.querySelectorAll && [n, ...n.querySelectorAll('a')].forEach(x => x.tagName === 'A' && fix(x))); } })
    .observe(document.documentElement, {subtree: true, childList: true, attributes: true, attributeFilter: ['href']});
  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('a').forEach(fix);
    const tag = document.createElement('div');
    tag.className = 'snapshot-tag';
    tag.textContent = `미리보기 · ${S.built_label} 기준 고정 자료`;
    document.body.append(tag);
  });
})(typeof window !== 'undefined' ? window : globalThis);
