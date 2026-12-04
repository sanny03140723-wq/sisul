'use strict';
/* Citizen-opinion monitor. Every figure comes from /api/monitor; post text is always set with textContent. */
const $ = (s, b = document) => b.querySelector(s);
const nf = new Intl.NumberFormat('ko-KR');
const CH = {news: '뉴스', blog: '블로그', cafe: '카페'};
const ST = {positive: '긍정', negative: '부정', neutral: '중립', mixed: '혼합'};
const WD = ['월', '화', '수', '목', '금', '토', '일'];
const NON_ROADS = new Set(['expressway-service', 'road-work-claims', 'road-alliance']);
const state = {days: 14, confident: true, start: null, end: null, facility: null, division: null, channel: null, data: null, request: 0, sims: []};
const reduce = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const md = d => `${+d.slice(5, 7)}/${+d.slice(8, 10)}`;
const signed = v => v === null || v === undefined ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v);

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = text;
  return n;
}
function colors() {
  return {pos: css('--pos'), neg: css('--neg'), neu: css('--neu'), mid: css('--mid'), brand: css('--brand'), text: css('--text'),
          text2: css('--text-2'), text3: css('--text-3'), surface: css('--surface'), line: css('--line'),
          news: css('--news'), blog: css('--blog'), cafe: css('--cafe')};
}
/* Diverging scale for a balance in [-1, 1]: negative orange, gray midpoint, positive blue. */
function balanceScale(c) {
  return d3.scaleLinear().domain([-1, 0, 1]).range([c.neg, c.mid, c.pos]).interpolate(d3.interpolateLab).clamp(true);
}
function safeUrl(u) { try { const x = new URL(u); return ['http:', 'https:'].includes(x.protocol) ? x.href : null; } catch { return null; } }
function emptyNote(box, text) { box.replaceChildren(el('p', 'empty', text)); }
function width(box, min = 300) { return Math.max(min, box.clientWidth || 600); }

/* ---------- tooltip ---------- */
const tip = $('#tooltip');
function showTip(event, title, rows = [], quote) {
  tip.replaceChildren(el('b', '', title));
  for (const [color, label, value] of rows) {
    const row = el('div', 'row'), left = el('span');
    if (color) { const d = el('i', 'dot'); d.style.background = color; left.append(d); }
    left.append(label);
    row.append(left, el('strong', '', value));
    tip.append(row);
  }
  if (quote) tip.append(el('span', 'q', quote));
  tip.hidden = false;
  const pad = 14, w = tip.offsetWidth, h = tip.offsetHeight;
  let x = event.clientX + pad, y = event.clientY + pad;
  if (x + w > innerWidth - 8) x = event.clientX - w - pad;
  if (y + h > innerHeight - 8) y = event.clientY - h - pad;
  tip.style.left = x + 'px'; tip.style.top = y + 'px';
}
function hideTip() { tip.hidden = true; }
function hover(sel, fn) { sel.on('pointermove', (ev, d) => fn(ev, d)).on('pointerleave', hideTip); }

/* ---------- drill-down: a click on a chart opens a callout that leads to the posts behind it ---------- */
// The posts page gets the dashboard's period, scope and confidence filter plus what was clicked;
// `back` brings the reader back to this dashboard view.
function postsUrl(extra) {
  const q = scopeQuery();
  for (const [k, v] of Object.entries(extra)) { if (v === null || v === undefined || v === '') q.delete(k); else q.set(k, v); }
  q.set('status', extra.status || '');
  if (extra.facility) q.delete('division');
  q.set('back', scopeQuery().toString());
  return '/monitor/posts?' + q;
}
const callout = el('div', 'drill'); callout.hidden = true; callout.setAttribute('role', 'dialog'); callout.setAttribute('aria-label', '원문 글로 이동');
document.body.append(callout);
/* title, info rows [color, label, value], actions [label, count or null, extra query]; target places it for keyboard use */
function drill(ev, title, rows, actions, target) {
  hideTip();
  const head = el('div', 'drill-head'); head.append(el('b', '', title));
  const close = el('button', 'drill-x', '✕'); close.type = 'button'; close.setAttribute('aria-label', '닫기');
  close.addEventListener('click', closeDrill);
  head.append(close);
  callout.replaceChildren(head);
  for (const [color, label, value] of rows) {
    const row = el('div', 'row'), left = el('span');
    if (color) { const dot = el('i', 'dot'); dot.style.background = color; left.append(dot); }
    left.append(label); row.append(left, el('strong', '', value)); callout.append(row);
  }
  const list = el('div', 'drill-actions');
  for (const [label, count, extra] of actions) {
    const a = el('a', 'drill-go'); a.href = postsUrl(extra);
    a.append(el('span', '', label));
    if (count !== null && count !== undefined) a.append(el('em', '', nf.format(count) + '건'));
    a.append(el('i', '', '→'));
    if (count === 0) a.classList.add('zero');
    list.append(a);
  }
  callout.append(list);
  callout.hidden = false;
  const pointer = ev && ev.clientX !== undefined && (ev.clientX || ev.clientY);
  let x, y;
  if (pointer) { x = ev.clientX; y = ev.clientY; }
  else { const r = (target || ev.target).getBoundingClientRect(); x = r.left + r.width / 2; y = r.top + r.height / 2; }
  const pad = 10, w = callout.offsetWidth, h = callout.offsetHeight;
  let left = x + pad, top = y + pad;
  if (left + w > innerWidth - 8) left = Math.max(8, x - w - pad);
  if (top + h > innerHeight - 8) top = Math.max(8, y - h - pad);
  callout.style.left = left + 'px'; callout.style.top = top + 'px';
  callout.dataset.y = scrollY;
  if (!pointer) list.querySelector('a').focus({preventScroll: true});
}
function closeDrill() { callout.hidden = true; }
document.addEventListener('pointerdown', ev => { if (!callout.hidden && !callout.contains(ev.target)) closeDrill(); }, true);
document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && !callout.hidden) closeDrill(); });
// A chart that changes the scope redraws the page, which can nudge the scroll; only a real scroll closes the callout.
addEventListener('scroll', () => { if (!callout.hidden && Math.abs(scrollY - +callout.dataset.y) > 60) closeDrill(); }, {passive: true});
// The usual three ways into a set of posts: complaints, praise, everything.
const byStatus = (neg, pos, all, extra = {}) => [['부정 글', neg, {...extra, status: 'negative'}],
  ['긍정 글', pos, {...extra, status: 'positive'}], ['전체 의견 글', all, {...extra, status: ''}]];
const opinions = v => v.positive + v.negative + v.neutral + v.mixed;

function countUp(node, value, fmt = v => nf.format(v)) {
  if (value === null || value === undefined) { node.textContent = '—'; return; }
  if (reduce()) { node.textContent = fmt(value); return; }
  const t0 = performance.now(), dur = 900;
  const step = now => {
    const t = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - t, 3);
    node.textContent = fmt(Math.round(value * e));
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/* ---------- data ---------- */
async function load() {
  const id = ++state.request;
  document.body.classList.add('loading');
  const q = scopeQuery();
  try {
    const res = await fetch('/api/monitor?' + q);
    const data = await res.json();
    if (id !== state.request) return;
    if (!res.ok || data.error) throw new Error(data.error || '조회 실패');
    state.data = data;
    render(data);
    if (location.hash === '#calendar' && !cal.open) openCalendar();
  } catch (err) {
    $('#period').textContent = '데이터를 불러오지 못했습니다. ' + err.message;
  } finally {
    if (id === state.request) document.body.classList.remove('loading');
  }
}

function scopeQuery(extra = {}) {
  const q = new URLSearchParams({days: state.days, ...extra});
  if (state.start && state.end) { q.set('start', state.start); q.set('end', state.end); }
  if (!state.confident) q.set('confident', '0');
  for (const k of ['facility', 'division', 'channel']) if (state[k]) q.set(k, state[k]);
  return q;
}
function render(d) {
  if (d.empty) { $('#period').textContent = '아직 저장된 판정이 없습니다.'; return; }
  state.sims.forEach(sim => sim.stop()); state.sims = [];
  renderHead(d);
  renderDock(d);
  const charts = [renderGauge, renderMini, renderWave, renderSunburst, renderNetwork, renderBubbles, renderTreemap,
                  renderHeat, renderTypes, renderRoads, renderRose, renderBump, renderStory, renderNotes];
  for (const draw of charts) {
    try { draw(d); } catch (err) { console.error(draw.name, err); }
  }
}

/* ---------- header, headline, alerts ---------- */
function renderHead(d) {
  const scopeName = d.facility ? d.facility.name : d.division || '서울시설공단 전 사업';
  $('#scope-name').textContent = d.channel ? `${scopeName} · ${CH[d.channel]}` : scopeName;
  $('#clear-facility').hidden = !(d.facility || d.division || d.channel);
  const last = d.last_collected_at ? new Date(d.last_collected_at) : null;
  const lastText = last ? new Intl.DateTimeFormat('ko-KR', {month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Seoul'}).format(last) : '기록 없음';
  const range = d.days === 1 ? d.end.replaceAll('-', '.') : `${d.start.replaceAll('-', '.')} – ${d.end.replaceAll('-', '.')}`;
  $('#period').textContent = `${range} · ${d.days}일 · 마지막 수집 ${lastText}`;
  $('#date-label').textContent = d.days === 1 ? dotted(d.end) : `${dotted(d.start)} – ${dotted(d.end)}`;
  $('#date-btn').classList.toggle('custom', !!d.custom);
  document.querySelectorAll('.segmented button').forEach(x => x.setAttribute('aria-checked', String(!d.custom && +x.dataset.days === d.days)));
  $('#posts-link').href = $('#cta').href = '/monitor/posts?' + scopeQuery();

  // One sentence instead of a row of numbers.
  const k = d.kpi, p = k.prev, h = $('#headline'); h.replaceChildren();
  const span = d.days === 1 ? '전날' : '직전 기간';
  const parts = [];
  if (p.negative) {
    const diff = Math.round((k.negative - p.negative) / p.negative * 100);
    parts.push([`${span}보다 부정 의견이 `, `${Math.abs(diff)}% ${diff >= 0 ? '늘었' : '줄었'}`, '고']);
  } else parts.push(['부정 의견 ', `${nf.format(k.negative)}건`, '이 있었고']);
  const scoped = d.scope_ids ? new Set(d.scope_ids) : null;
  const busiest = d.divisions.flatMap(x => x.items).filter(x => x.id !== 'seoul-facilities' && (!scoped || scoped.has(x.id)))
    .sort((a, b) => (b.negative + b.positive) - (a.negative + a.positive))[0];
  if (!d.facility && busiest && busiest.negative + busiest.positive) parts.push([', 의견이 가장 많은 사업은 ', busiest.name, '입니다.']);
  else parts.push([', 긍정 의견은 ', `${nf.format(k.positive)}건`, '입니다.']);
  for (const [a, b, c] of parts) h.append(a, el('em', '', b), c);

  const strip = $('#alert-strip'); strip.replaceChildren();
  if (!d.alerts.length) {
    strip.append(el('span', 'calm-chip', `✓ ${md(d.end)} 부정 급증 사업 없음`));
  } else {
    for (const a of d.alerts) {
      const chip = el('button', 'alert-chip'); chip.type = 'button';
      chip.append(el('i', '', '!'), `${a.name} 부정 ${a.today}건 · 평소의 ${a.ratio}배`);
      chip.addEventListener('click', () => setScope({facility: a.id}));
      strip.append(chip);
    }
  }
}

/* ---------- filter dock: channel, division and facility chips ---------- */
function chip(label, count, pressed, color, onClick, extra) {
  const b = el('button', 'chip'); b.type = 'button';
  b.setAttribute('aria-pressed', String(pressed));
  if (color) { b.style.setProperty('--chip', color); const dot = el('i', 'dot'); dot.style.background = color; b.append(dot); }
  b.append(label);
  if (extra) b.append(extra);
  if (count !== null && count !== undefined) b.append(el('span', 'n', nf.format(count)));
  b.addEventListener('click', onClick);
  return b;
}
function renderDock(d) {
  const c = colors(), bal = balanceScale(c);
  const all = d3.sum(Object.values(d.channels), v => v.relevant);
  $('#channel-chips').replaceChildren(
    chip('전체 채널', all, !state.channel, null, () => setScope({channel: null})),
    ...['news', 'blog', 'cafe'].map(ch => chip(CH[ch], d.channels[ch].relevant, state.channel === ch, c[ch],
      () => setScope({channel: state.channel === ch ? null : ch}))));
  const total = d3.sum(d.divisions, x => x.relevant);
  const divChips = d.divisions.map(div => {
    const dot = el('i', 'idx-dot'); dot.style.background = div.index === null ? c.neu : bal(div.index / 100);
    const alert = div.items.some(i => i.alert) ? el('i', 'pulse') : null;
    const extra = document.createDocumentFragment(); extra.append(dot); if (alert) extra.append(alert);
    return chip(div.name, div.relevant, state.division === div.name && !state.facility, null,
      () => setScope({division: state.division === div.name && !state.facility ? null : div.name, facility: null}), extra);
  });
  $('#division-chips').replaceChildren(chip('전체 사업', total, !state.division && !state.facility, null,
    () => setScope({division: null, facility: null})), ...divChips);
  const row = $('#facility-row'), current = d.divisions.find(x => x.name === (state.division || d.division));
  row.hidden = !current || current.items.length < 2;
  if (!row.hidden) {
    $('#facility-chips').replaceChildren(...[...current.items].sort((a, b) => b.relevant - a.relevant).map(it => {
      const extra = it.alert ? el('i', 'pulse') : null;
      return chip(it.name, it.relevant, state.facility === it.id, null,
        () => setScope({facility: state.facility === it.id ? null : it.id, division: current.name}), extra);
    }));
  }
}

/* ---------- sentiment gauge ---------- */
function renderGauge(d) {
  const box = $('#gauge'); box.replaceChildren();
  const v = d.kpi.index, W = 400, H = 300, r = 168, cx = W / 2, cy = 190;
  box.setAttribute('aria-label', v === null ? '감성지수: 의견이 적어 산출하지 않음' : `감성지수 ${signed(v)}`);
  const svg = d3.select(box).append('svg').attr('viewBox', `0 0 ${W} ${H}`);
  box.classList.add('drillable');
  box.onclick = ev => drill(ev, '선택 기간 전체 의견', [[null, '감성지수', v === null ? '—' : signed(v)]],
    byStatus(d.kpi.negative, d.kpi.positive, opinions(d.kpi)));
  const hot = d3.scaleLinear().domain([-1, 0, 1]).range(['#ff9b6b', 'rgba(255,255,255,.55)', '#8fd8ff']).interpolate(d3.interpolateLab);
  const g = svg.append('g').attr('transform', `translate(${cx},${cy})`);
  const arc = d3.arc().innerRadius(r - 20).outerRadius(r).cornerRadius(2);
  const n = 60;
  for (let i = 0; i < n; i++) {
    const a0 = -Math.PI / 2 + i / n * Math.PI, a1 = a0 + Math.PI / n + 0.004;
    g.append('path').attr('d', arc({startAngle: a0, endAngle: a1})).attr('fill', hot(i / (n - 1) * 2 - 1))
      .call(seg => reduce() ? seg : seg.attr('opacity', 0).transition().delay(i * 8).duration(300).attr('opacity', 1));
  }
  for (const t of [-100, -50, 0, 50, 100]) {
    const a = t / 100 * Math.PI / 2;
    g.append('line').attr('x1', Math.sin(a) * (r - 26)).attr('y1', -Math.cos(a) * (r - 26))
      .attr('x2', Math.sin(a) * (r - 32)).attr('y2', -Math.cos(a) * (r - 32)).attr('stroke', 'rgba(255,255,255,.6)');
  }
  const tick = (x, y, text, anchor) => svg.append('text').attr('class', 'g-tick').attr('x', x).attr('y', y).attr('text-anchor', anchor).text(text);
  tick(cx - r + 10, cy + 22, '−100 불만', 'start'); tick(cx + r - 10, cy + 22, '호평 +100', 'end'); tick(cx, cy - r - 10, '0', 'middle');
  const value = svg.append('text').attr('class', 'g-value').attr('x', cx).attr('y', cy + 66).attr('text-anchor', 'middle');
  svg.append('text').attr('class', 'g-label').attr('x', cx).attr('y', cy + 92).attr('text-anchor', 'middle')
    .text(v === null ? '의견이 적어 산출하지 않음' : `감성지수 · 직전 ${d.kpi.prev.index === null ? '—' : signed(d.kpi.prev.index)}`);
  if (v === null) { value.text('—'); return; }
  countUp(value.node(), v, signed);
  const needle = g.append('g');
  needle.append('path').attr('d', `M-6,0 L0,${-(r - 34)} L6,0 Z`).attr('fill', '#fff').attr('opacity', .95);
  needle.append('circle').attr('r', 10).attr('fill', '#fff');
  needle.append('circle').attr('r', 4).attr('fill', '#0071b5');
  const target = v / 100 * 90;
  if (reduce()) needle.attr('transform', `rotate(${target})`);
  else needle.attr('transform', 'rotate(-90)').transition().duration(1300).ease(d3.easeElasticOut.amplitude(1).period(.5))
    .attrTween('transform', () => t => `rotate(${-90 + (target + 90) * t})`);
}

function renderMini(d) {
  const box = $('#mini-stats'); box.replaceChildren();
  const k = d.kpi, p = k.prev, t = d.trend;
  const tiles = [['관련 글', k.relevant, p.relevant, t.map(x => x.relevant), '#ffffff', ''],
                 ['긍정', k.positive, p.positive, t.map(x => x.positive), '#9fdcff', 'positive'],
                 ['부정', k.negative, p.negative, t.map(x => x.negative), '#ffb08c', 'negative']];
  tiles.forEach(([label, value, prev, series, color, status], i) => {
    const m = el('div', 'mini'); m.style.animationDelay = i * 70 + 'ms';
    const lab = el('span'); const dot = el('i', 'dot'); dot.style.background = color; lab.append(dot, label);
    const b = el('b'); countUp(b, value);
    const diff = prev ? Math.round((value - prev) / prev * 100) : null;
    m.append(lab, b, el('small', '', diff === null ? '이전 기간 0건' : `${diff >= 0 ? '▲' : '▼'} ${Math.abs(diff)}%`));
    m.classList.add('drillable'); m.tabIndex = 0; m.setAttribute('role', 'button');
    const open = ev => drill(ev, label, [[null, '선택 기간', nf.format(value) + '건']],
      [[status ? `${label} 글 보기` : '의견 글 보기', status ? value : opinions(k), {status}]], m);
    m.addEventListener('click', open);
    m.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); open(ev); } });
    const W = 160, H = 26, x = d3.scaleLinear().domain([0, series.length - 1]).range([0, W]);
    const y = d3.scaleLinear().domain([0, d3.max(series) || 1]).range([H - 2, 2]);
    const s = d3.select(m).append('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('preserveAspectRatio', 'none').attr('aria-hidden', 'true');
    s.append('path').attr('d', d3.area().x((_, i) => x(i)).y0(H).y1(v => y(v)).curve(d3.curveMonotoneX)(series)).attr('fill', color).attr('opacity', .18);
    s.append('path').attr('d', d3.line().x((_, i) => x(i)).y(v => y(v)).curve(d3.curveMonotoneX)(series)).attr('fill', 'none')
      .attr('stroke', color).attr('stroke-width', 2).attr('vector-effect', 'non-scaling-stroke');
    box.append(m);
  });
}

/* ---------- opinion wave: positive above, negative below ---------- */
function renderWave(d) {
  const c = colors(), box = $('#wave'); box.replaceChildren();
  $('#wave-legend').replaceChildren(...[[c.pos, '긍정'], [c.neg, '부정']].map(([col, t]) => { const s = el('span'); const i = el('i', 'dot'); i.style.background = col; s.append(i, t); return s; }));
  const rows = d.trend, W = width(box), H = 300, m = {t: 16, r: 18, b: 28, l: 38};
  const x = d3.scalePoint().domain(rows.map(r => r.date)).range([m.l, W - m.r]);
  const max = d3.max(rows, r => Math.max(r.positive, r.negative)) || 4;
  const y = d3.scaleLinear().domain([-max, max]).nice().range([H - m.b, m.t]);
  const svg = d3.select(box).append('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img')
    .attr('aria-label', `일별 긍정·부정 의견, ${d.start}부터 ${d.end}까지`);
  const defs = svg.append('defs');
  const grad = (id, col, up) => {
    const lg = defs.append('linearGradient').attr('id', id).attr('x1', 0).attr('x2', 0).attr('y1', up ? 0 : 1).attr('y2', up ? 1 : 0);
    lg.append('stop').attr('offset', 0).attr('stop-color', col).attr('stop-opacity', .55);
    lg.append('stop').attr('offset', 1).attr('stop-color', col).attr('stop-opacity', .04);
  };
  grad('wave-pos', c.pos, true); grad('wave-neg', c.neg, false);
  // Selected period inside the wider context window.
  const first = rows.findIndex(r => r.date >= d.start);
  if (first > 0) {
    const step = x.step(), left = x(rows[first].date) - step / 2;
    svg.append('rect').attr('x', left).attr('y', m.t).attr('width', W - m.r - left + 4).attr('height', H - m.t - m.b).attr('rx', 10).attr('fill', c.brand).attr('opacity', .07);
    svg.append('text').attr('class', 'lbl-2').attr('x', left + 8).attr('y', m.t + 14).attr('fill', c.brand).text(d.days === 1 ? '기준일' : '선택 기간');
  }
  svg.append('g').attr('class', 'axis').attr('transform', `translate(${m.l},0)`)
    .call(d3.axisLeft(y).ticks(5).tickFormat(v => nf.format(Math.abs(v))).tickSize(-(W - m.l - m.r)))
    .call(g => g.selectAll('.tick line').attr('class', 'grid-line')).call(g => g.select('.domain').remove());
  const every = Math.ceil(rows.length / (W < 600 ? 5 : 9));
  svg.append('g').attr('class', 'axis').attr('transform', `translate(0,${H - m.b})`)
    .call(d3.axisBottom(x).tickValues(rows.map(r => r.date).filter((_, i) => i % every === 0 || i === rows.length - 1)).tickFormat(md).tickSize(0).tickPadding(10))
    .call(g => g.select('.domain').remove());
  svg.append('line').attr('class', 'zero-line').attr('x1', m.l).attr('x2', W - m.r).attr('y1', y(0)).attr('y2', y(0));
  const curve = d3.curveMonotoneX;
  const areas = [['positive', 1, 'url(#wave-pos)', c.pos], ['negative', -1, 'url(#wave-neg)', c.neg]];
  for (const [key, sign, fill, stroke] of areas) {
    const area = d3.area().x(r => x(r.date)).y0(y(0)).y1(r => y(sign * r[key])).curve(curve);
    const line = d3.line().x(r => x(r.date)).y(r => y(sign * r[key])).curve(curve);
    const zero = d3.area().x(r => x(r.date)).y0(y(0)).y1(y(0)).curve(curve);
    const a = svg.append('path').attr('fill', fill).attr('d', reduce() ? area(rows) : zero(rows));
    const l = svg.append('path').attr('fill', 'none').attr('stroke', stroke).attr('stroke-width', 2.2).attr('d', reduce() ? line(rows) : d3.line().x(r => x(r.date)).y(y(0)).curve(curve)(rows));
    if (!reduce()) { a.transition().duration(900).ease(d3.easeCubicOut).attr('d', area(rows)); l.transition().duration(900).ease(d3.easeCubicOut).attr('d', line(rows)); }
  }
  // Peak labels: the largest negative and positive day in the period.
  for (const [key, sign, col] of [['negative', -1, c.neg], ['positive', 1, c.pos]]) {
    const peak = d3.greatest(rows.filter(r => r.date >= d.start), r => r[key]);
    if (!peak || !peak[key]) continue;
    svg.append('circle').attr('cx', x(peak.date)).attr('cy', y(sign * peak[key])).attr('r', 4.5).attr('fill', col).attr('stroke', c.surface).attr('stroke-width', 2);
    const right = x(peak.date) < W - 90;
    svg.append('text').attr('class', 'lbl').attr('x', x(peak.date) + (right ? 9 : -9)).attr('y', y(sign * peak[key]) + (sign > 0 ? -6 : 14)).attr('text-anchor', right ? 'start' : 'end')
      .text(`${md(peak.date)} ${nf.format(peak[key])}`);
  }
  // Alert days pulse on the negative side.
  for (const a of d.alerts) {
    const yy = y(-rows.find(r => r.date === d.end).negative) + 0;
    svg.append('circle').attr('cx', x(d.end)).attr('cy', yy).attr('r', 7).attr('fill', 'none').attr('stroke', css('--critical')).attr('stroke-width', 2)
      .append('animate').attr('attributeName', 'r').attr('values', '6;13;6').attr('dur', '1.8s').attr('repeatCount', 'indefinite');
    break;
  }
  const cross = svg.append('line').attr('class', 'crosshair').attr('y1', m.t).attr('y2', H - m.b).attr('visibility', 'hidden');
  svg.append('rect').attr('x', m.l).attr('y', 0).attr('width', W - m.l - m.r).attr('height', H).attr('fill', 'transparent')
    .on('pointermove', ev => {
      const [px] = d3.pointer(ev);
      const i = Math.max(0, Math.min(rows.length - 1, Math.round((px - m.l) / (x.step() || 1))));
      const r = rows[i];
      cross.attr('x1', x(r.date)).attr('x2', x(r.date)).attr('visibility', 'visible');
      showTip(ev, r.date.replaceAll('-', '.'), [[c.pos, '긍정', nf.format(r.positive)], [c.neg, '부정', nf.format(r.negative)], [c.neu, '중립', nf.format(r.neutral)]]);
    }).on('pointerleave', () => { cross.attr('visibility', 'hidden'); hideTip(); })
    .on('click', ev => {
      const [px] = d3.pointer(ev);
      const r = rows[Math.max(0, Math.min(rows.length - 1, Math.round((px - m.l) / (x.step() || 1))))];
      drill(ev, `${dotted(r.date)} 의견`, [], byStatus(r.negative, r.positive, opinions(r), {start: r.date, end: r.date}));
    }).style('cursor', 'pointer');

  const table = el('table'), head = el('tr');
  for (const h of ['날짜', '긍정', '부정', '중립']) head.append(el('th', '', h));
  table.append(head);
  for (const r of rows) { const tr = el('tr'); for (const v of [r.date, r.positive, r.negative, r.neutral]) tr.append(el('td', '', typeof v === 'number' ? nf.format(v) : v)); table.append(tr); }
  $('#wave-table').replaceChildren(table);
}

/* ---------- channel donuts: one per channel, same order and colors ---------- */
function legendItems(items) {
  return items.map(([col, t, ring]) => {
    const s = el('span'), i = el('i', 'dot');
    i.style.background = ring ? 'transparent' : col;
    if (ring) i.style.border = `2px solid ${col}`;
    s.append(i, t); return s;
  });
}
function renderSunburst(d) {
  const c = colors(), box = $('#sunburst'); box.replaceChildren();
  const leg = $('#channel-legend'); leg.replaceChildren();
  const row1 = el('div'), row2 = el('div');
  row1.append(...legendItems([[c.pos, '긍정'], [c.neu, '중립·혼합'], [c.neg, '부정']]));
  row2.append(...legendItems([[c.news, '뉴스', true], [c.blog, '블로그', true], [c.cafe, '카페', true]]));
  leg.append(row1, row2);
  const W = width(box, 280), S = Math.min(190, (W - 16) / 3), R = S / 2;
  for (const ch of ['news', 'blog', 'cafe']) {
    const v = d.channels[ch] || {relevant: 0, positive: 0, negative: 0, neutral: 0, mixed: 0};
    const fig = el('figure');
    if (state.channel && state.channel !== ch) fig.classList.add('dimmed');
    fig.style.cursor = 'pointer';
    fig.title = state.channel === ch ? '전체 채널 보기' : `${CH[ch]}만 보기`;
    fig.addEventListener('click', ev => {
      setScope({channel: state.channel === ch ? null : ch});
      const slice = ev.target.classList.contains('pop') ? d3.select(ev.target).datum().data[0] : null;
      const at = {channel: ch};
      if (slice === 'neutral') drill(ev, `${CH[ch]} · 중립·혼합`, [], [['중립 글', v.neutral, {...at, status: 'neutral'}], ['혼합 글', v.mixed, {...at, status: 'mixed'}]]);
      else if (slice) drill(ev, `${CH[ch]} · ${ST[slice]}`, [], [[`${ST[slice]} 글`, v[slice], {...at, status: slice}]]);
      else drill(ev, CH[ch], [], byStatus(v.negative, v.positive, opinions(v), at));
    });
    const svg = d3.select(fig).append('svg').attr('viewBox', `${-R} ${-R} ${S} ${S}`).attr('role', 'img')
      .attr('aria-label', `${CH[ch]} 긍정 ${v.positive} 중립 ${v.neutral + v.mixed} 부정 ${v.negative}`);
    // Thin outer ring in the channel color names the channel; the thick ring holds the opinions.
    svg.append('circle').attr('r', R - 3).attr('fill', 'none').attr('stroke', c[ch]).attr('stroke-width', 4)
      .attr('stroke-dasharray', v.relevant ? null : '4 5');
    const parts = [['positive', v.positive, c.pos], ['neutral', v.neutral + v.mixed, c.neu], ['negative', v.negative, c.neg]].filter(x => x[1]);
    const arc = d3.arc().innerRadius(R * .6).outerRadius(R - 11).cornerRadius(3);
    if (parts.length) {
      const pie = d3.pie().value(x => x[1]).sort(null).padAngle(.035)(parts);
      const p = svg.selectAll('path').data(pie).join('path').attr('class', 'pop').attr('fill', a => a.data[2]).attr('stroke', c.surface).attr('stroke-width', 2);
      if (reduce()) p.attr('d', arc); else p.transition().duration(800).attrTween('d', a => { const i = d3.interpolate(a.startAngle, a.endAngle); return t => arc({...a, endAngle: i(t)}); });
      popOut(p, arc, 6);
      hover(p, (ev, a) => showTip(ev, `${CH[ch]} · ${ST[a.data[0]].replace('중립', '중립·혼합')}`,
        [[a.data[2], '글 수', nf.format(a.data[1])], [null, '비중', (a.data[1] / v.relevant * 100).toFixed(0) + '%']]));
    }
    const num = svg.append('text').attr('text-anchor', 'middle').attr('y', 4).attr('font-size', 24).attr('font-weight', 800).attr('fill', c.text);
    if (v.relevant) countUp(num.node(), v.relevant); else num.text('—');
    svg.append('text').attr('text-anchor', 'middle').attr('y', 24).attr('font-size', 13).attr('font-weight', 800).attr('fill', c[ch]).text(CH[ch]);
    const cap = el('figcaption');
    if (v.relevant) {
      const share = k => Math.round(v[k] / v.relevant * 100) + '%';
      const neg = el('span'); neg.append(el('b', '', '부정 '), share('negative'));
      const pos = el('span'); pos.append(el('b', '', '긍정 '), share('positive'));
      cap.append(neg, pos);
    } else cap.append(ch === 'cafe' ? '일일 수집이 쌓이면 표시' : '해당 기간 글 없음');
    fig.append(cap);
    box.append(fig);
  }
}

/* ---------- co-occurrence network ---------- */
function renderNetwork(d) {
  const c = colors(), box = $('#network'); box.replaceChildren();
  const net = d.network, words = net.nodes.filter(n => n.kind === 'word');
  const bal = balanceScale(c);
  $('#net-legend').replaceChildren(...[[c.neg, '부정 위주'], [c.mid, '반반'], [c.pos, '긍정 위주'], [c.text, '사업']].map(([col, t]) => {
    const s = el('span'); const i = el('i', 'dot'); i.style.background = col; if (t === '반반') i.style.border = `1px solid ${c.text3}`; s.append(i, t); return s; }));
  if (words.length < 3) return emptyNote(box, '연결을 그릴 만큼 의견이 많지 않습니다.');
  const W = width(box), H = box.clientHeight || 440;
  const nodes = net.nodes.map(n => ({...n})), links = net.edges.map(e => ({...e}));
  const maxN = d3.max(words, n => n.n), r = d3.scaleSqrt().domain([1, maxN]).range([7, 30]);
  const wmax = d3.max(links, l => l.n) || 1;
  const svg = d3.select(box).append('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img').attr('aria-label', '연관어 네트워크');
  const glow = svg.append('defs').append('filter').attr('id', 'net-glow').attr('x', '-50%').attr('y', '-50%').attr('width', '200%').attr('height', '200%');
  glow.append('feGaussianBlur').attr('stdDeviation', 3).attr('result', 'b');
  const merge = glow.append('feMerge'); merge.append('feMergeNode').attr('in', 'b'); merge.append('feMergeNode').attr('in', 'SourceGraphic');
  const link = svg.append('g').selectAll('line').data(links).join('line')
    .attr('stroke-width', l => 0.6 + 3 * l.n / wmax).attr('stroke-opacity', l => .18 + .4 * l.n / wmax);
  const node = svg.append('g').selectAll('g').data(nodes).join('g').attr('class', n => 'node' + (n.kind === 'facility' ? ' fac' : ''));
  node.filter(n => n.kind === 'word').append('circle').attr('r', n => r(n.n)).attr('fill', n => bal(1 - 2 * n.neg / n.n)).attr('filter', 'url(#net-glow)');
  node.filter(n => n.kind === 'word').append('text').attr('text-anchor', 'middle').attr('dy', n => r(n.n) > 16 ? 4 : -r(n.n) - 4)
    .attr('font-size', n => r(n.n) > 16 ? 12 : 11).attr('fill', n => r(n.n) > 16 ? '#fff' : c.text).style('stroke', n => r(n.n) > 16 ? 'none' : null).text(n => n.id);
  const fac = node.filter(n => n.kind === 'facility');
  fac.append('rect').attr('rx', 6).attr('height', 24).attr('y', -12).attr('fill', c.text).attr('stroke', c.surface).attr('stroke-width', 2);
  fac.append('text').attr('text-anchor', 'middle').attr('dy', 4).attr('font-size', 12).attr('fill', c.surface).style('stroke', 'none').text(n => n.label);
  fac.each(function () { const t = this.querySelector('text'); const w = t.getComputedTextLength() + 20; this.querySelector('rect').setAttribute('width', w); this.querySelector('rect').setAttribute('x', -w / 2); });
  hover(node, (ev, n) => showTip(ev, n.kind === 'facility' ? n.label : n.id, n.kind === 'facility' ? [[c.text, '의견 글', nf.format(n.n)]] :
    [[null, '글 수', nf.format(n.n)], [c.neg, '부정 글', nf.format(n.neg)], [c.pos, '그 밖', nf.format(n.n - n.neg)]]));
  let focus = null;
  const neighbors = n => new Set([n.id, ...links.filter(l => l.source.id === n.id || l.target.id === n.id).flatMap(l => [l.source.id, l.target.id])]);
  node.on('click', (ev, n) => {
    focus = focus === n.id ? null : n.id;
    const keep = focus ? neighbors(n) : null;
    node.classed('faded', x => keep && !keep.has(x.id));
    link.classed('faded', l => keep && !(keep.has(l.source.id) && keep.has(l.target.id) && (l.source.id === focus || l.target.id === focus)));
    if (n.kind === 'facility') drill(ev, n.label, [[c.text, '의견 글', nf.format(n.n)]], [['원문 글 보기', null, {facility: n.id.slice(4), status: ''}]]);
    else drill(ev, `‘${n.id}’`, [[c.neg, '부정 글', nf.format(n.neg)], [c.pos, '그 밖', nf.format(n.n - n.neg)]],
      [[`근거에 ‘${n.id}’가 나온 글`, null, {q: n.id, by: 'word', status: ''}], ['그중 부정 글', null, {q: n.id, by: 'word', status: 'negative'}]]);
  });
  const sim = d3.forceSimulation(nodes)
    .force('link', d3.forceLink(links).id(n => n.id).distance(l => 70 - 30 * l.n / wmax).strength(.5))
    .force('charge', d3.forceManyBody().strength(n => n.kind === 'facility' ? -320 : -150).distanceMax(Math.max(260, W / 3)))
    .force('collide', d3.forceCollide(n => n.kind === 'facility' ? 46 : r(n.n) + 6))
    .force('x', d3.forceX(W / 2).strength(W > 800 ? .025 : .06)).force('y', d3.forceY(H / 2).strength(.07));
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  sim.on('tick', () => {
    for (const n of nodes) { n.x = clamp(n.x, 40, W - 40); n.y = clamp(n.y, 24, H - 24); }
    link.attr('x1', l => l.source.x).attr('y1', l => l.source.y).attr('x2', l => l.target.x).attr('y2', l => l.target.y);
    node.attr('transform', n => `translate(${n.x},${n.y})`);
  });
  if (reduce()) { sim.stop(); for (let i = 0; i < 300; i++) sim.tick(); sim.on('tick')(); }
  else breathe(sim, nodes);
  node.call(d3.drag().on('start', (ev, n) => { if (!ev.active) sim.alphaTarget(.25).restart(); n.fx = n.x; n.fy = n.y; })
    .on('drag', (ev, n) => { n.fx = ev.x; n.fy = ev.y; }).on('end', (ev, n) => { if (!ev.active) sim.alphaTarget(reduce() ? 0 : .012); n.fx = null; n.fy = null; }));
  state.sims.push(sim);
}

/* ---------- motion helpers ---------- */
// A small random drift keeps force layouts alive after they settle.
function breathe(sim, nodes, amount = .06) {
  sim.force('drift', () => { for (const n of nodes) { n.vx += (Math.random() - .5) * amount; n.vy += (Math.random() - .5) * amount; } });
  sim.alphaTarget(.012).restart();
}
// Pie slices slide out from the center on hover.
function popOut(sel, arc, dist) {
  sel.on('pointerenter.pop', function (ev, a) { const [x, y] = arc.centroid(a), k = dist / Math.hypot(x, y || 1);
    d3.select(this).interrupt('pop').transition('pop').duration(180).attr('transform', `translate(${x * k},${y * k})`); })
    .on('pointerleave.pop', function () { d3.select(this).transition('pop').duration(220).attr('transform', null); });
}

/* ---------- keyword bubbles: two floating clusters ---------- */
function renderBubbles(d) {
  const c = colors(), box = $('#bubbles'); box.replaceChildren();
  const neg = d.keywords.negative.slice(0, 18), pos = d.keywords.positive.slice(0, 18);
  if (!neg.length && !pos.length) return emptyNote(box, '해당 기간 의견이 없습니다.');
  const W = width(box), H = box.clientHeight || 440;
  const svg = d3.select(box).append('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img').attr('aria-label', '부정·긍정 키워드 버블');
  const defs = svg.append('defs');
  for (const [id, col] of [['bub-neg', c.neg], ['bub-pos', c.pos]]) {
    const g = defs.append('radialGradient').attr('id', id).attr('cx', '32%').attr('cy', '28%');
    g.append('stop').attr('offset', 0).attr('stop-color', '#fff').attr('stop-opacity', .6);
    g.append('stop').attr('offset', .6).attr('stop-color', col);
    g.append('stop').attr('offset', 1).attr('stop-color', d3.color(col).darker(.4));
  }
  const max = d3.max([...neg, ...pos], x => x[1]) || 1;
  const r = d3.scaleSqrt().domain([0, max]).range([10, Math.min(W / 2, H) / 6.2]);
  const sides = [['부정', neg, 'bub-neg', W * .27, c.neg], ['긍정', pos, 'bub-pos', W * .73, c.pos]];
  const nodes = sides.flatMap(([label, list, grad, cx, col]) => list.map(([w, n]) => ({w, n, label, grad, cx, col, r: r(n),
    x: cx + (Math.random() - .5) * 60, y: H / 2 + (Math.random() - .5) * 60})));
  for (const [label, list, , cx, col] of sides) {
    svg.append('text').attr('class', 'lbl').attr('x', cx).attr('y', 22).attr('text-anchor', 'middle').attr('fill', col).text(`${label} 키워드`);
    if (!list.length) svg.append('text').attr('class', 'lbl-2').attr('x', cx).attr('y', H / 2).attr('text-anchor', 'middle').text(`이 조건에는 ${label} 글이 없습니다`);
  }
  const g = svg.selectAll('g.float-bubble').data(nodes).join('g').attr('class', 'float-bubble');
  const circle = g.append('circle').attr('fill', n => `url(#${n.grad})`).attr('r', reduce() ? n => n.r : 0);
  if (!reduce()) circle.transition().delay((_, i) => i * 30).duration(700).ease(d3.easeBackOut.overshoot(1.6)).attr('r', n => n.r);
  g.append('text').attr('text-anchor', 'middle').attr('dy', 4).attr('fill', '#fff').attr('font-weight', 700).attr('pointer-events', 'none')
    .attr('font-size', n => Math.max(10, Math.min(16, n.r / 2.5))).text(n => n.r > 16 ? n.w : '');
  hover(g, (ev, n) => showTip(ev, n.w, [[n.col, `${n.label} 글`, nf.format(n.n)]]));
  g.style('cursor', 'pointer').on('click', (ev, n) => drill(ev, `‘${n.w}’`, [[n.col, `${n.label} 글`, nf.format(n.n)]],
    [[`근거에 ‘${n.w}’가 나온 ${n.label} 글`, null, {q: n.w, by: 'word', status: n.label === '부정' ? 'negative' : 'positive'}]]));
  const sim = d3.forceSimulation(nodes)
    .force('x', d3.forceX(n => n.cx).strength(.07)).force('y', d3.forceY(H / 2 + 12).strength(.09))
    .force('collide', d3.forceCollide(n => n.r + 2.5).strength(.9).iterations(2));
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  sim.on('tick', () => {
    for (const n of nodes) { n.x = clamp(n.x, n.r + 2, W - n.r - 2); n.y = clamp(n.y, n.r + 34, H - n.r - 2); }
    g.attr('transform', n => `translate(${n.x},${n.y})`);
  });
  if (reduce()) { sim.stop(); for (let i = 0; i < 300; i++) sim.tick(); sim.on('tick')(); }
  else breathe(sim, nodes, .1);
  g.call(d3.drag().on('start', (ev, n) => { if (!ev.active) sim.alphaTarget(.3).restart(); n.fx = n.x; n.fy = n.y; })
    .on('drag', (ev, n) => { n.fx = ev.x; n.fy = ev.y; }).on('end', (ev, n) => { if (!ev.active) sim.alphaTarget(reduce() ? 0 : .012); n.fx = null; n.fy = null; }));
  state.sims.push(sim);
}

/* ---------- division treemap ---------- */
function renderTreemap(d) {
  const c = colors(), box = $('#treemap'); box.replaceChildren();
  const bal = balanceScale(c);
  const leg = $('#tree-legend'); leg.replaceChildren();
  const bar = el('i'); bar.style.background = `linear-gradient(90deg, ${c.neg}, ${c.mid}, ${c.pos})`;
  leg.append('불만 많음', bar, '호평 많음');
  const data = {name: 'root', children: d.divisions.map(div => ({name: div.name, children: div.items.filter(i => i.relevant).map(i => ({...i, value: i.relevant}))}))
    .filter(div => div.children.length)};
  if (!data.children.length) return emptyNote(box, '해당 기간 관련 글이 없습니다.');
  const W = width(box), H = W < 700 ? 520 : 420;
  const root = d3.treemap().size([W, H]).paddingOuter(4).paddingTop(22).paddingInner(3).round(true).tile(d3.treemapSquarify.ratio(1.3))(
    d3.hierarchy(data).sum(x => x.value || 0).sort((a, b) => b.value - a.value));
  const svg = d3.select(box).append('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img').attr('aria-label', '사업 분야별 관련 글 수와 감성지수');
  const defs = svg.append('defs');
  const pat = defs.append('pattern').attr('id', 'thin-hatch').attr('width', 6).attr('height', 6).attr('patternUnits', 'userSpaceOnUse').attr('patternTransform', 'rotate(45)');
  pat.append('rect').attr('width', 6).attr('height', 6).attr('fill', c.mid);
  pat.append('line').attr('x1', 0).attr('y1', 0).attr('x2', 0).attr('y2', 6).attr('stroke', c.neu).attr('stroke-width', 2);
  svg.selectAll('g.grp').data(root.children).join('g').attr('class', 'grp').call(g => {
    g.append('rect').attr('x', x => x.x0).attr('y', x => x.y0).attr('width', x => x.x1 - x.x0).attr('height', x => x.y1 - x.y0).attr('rx', 10)
      .attr('fill', c.line).attr('opacity', .45);
    g.append('text').attr('class', 'tm-group').attr('x', x => x.x0 + 8).attr('y', x => x.y0 + 15)
      .text(x => {
        const w = x.x1 - x.x0, idx = x.data.children, pos = d3.sum(idx, i => i.positive), neg = d3.sum(idx, i => i.negative);
        const full = `${x.data.name} · ${nf.format(x.value)}건` + (pos + neg >= 5 ? ` · 지수 ${signed(Math.round(100 * (pos - neg) / (pos + neg)))}` : '');
        const fit = Math.floor((w - 12) / 7.5);
        if (fit >= full.length) return full;
        if (fit >= x.data.name.length) return x.data.name;
        return fit >= 3 ? x.data.name.slice(0, fit - 1) + '…' : '';
      });
  });
  const tile = svg.selectAll('g.tm-tile').data(root.leaves()).join('g')
    .attr('class', x => 'tm-tile' + (d.scope_ids ? (d.scope_ids.includes(x.data.id) ? (state.facility ? ' on' : '') : ' dim') : '')).attr('transform', x => `translate(${x.x0},${x.y0})`)
    .attr('tabindex', 0).attr('role', 'button').attr('aria-label', x => `${x.data.name} 감성지수 ${x.data.thin ? '의견 부족' : signed(x.data.index)}`);
  tile.append('rect').attr('width', x => x.x1 - x.x0).attr('height', x => x.y1 - x.y0).attr('rx', 6)
    .attr('fill', x => x.data.thin ? 'url(#thin-hatch)' : bal(x.data.index / 100)).attr('opacity', reduce() ? 1 : 0)
    .transition().delay((_, i) => i * 25).duration(500).attr('opacity', 1);
  const ink = x => { if (x.data.thin) return c.text2; const col = d3.lab(bal(x.data.index / 100)); return col.l > 62 ? '#16202a' : '#fff'; };
  tile.append('text').attr('x', 8).attr('y', 20).attr('font-weight', 800).attr('font-size', x => (x.x1 - x.x0) > 120 ? 14 : 12).attr('fill', ink)
    .text(x => { const w = x.x1 - x.x0, fit = Math.floor((w - 12) / ((w > 120 ? 14 : 12) * .92)); if (w <= 54 || x.y1 - x.y0 <= 26) return ''; return x.data.name.length > fit ? x.data.name.slice(0, Math.max(2, fit - 1)) + '…' : x.data.name; });
  tile.append('text').attr('x', 8).attr('y', 38).attr('font-size', 12).attr('font-weight', 600).attr('fill', ink).attr('opacity', .9)
    .text(x => (x.x1 - x.x0) > 70 && (x.y1 - x.y0) > 46 ? (x.data.thin ? `${nf.format(x.data.relevant)}건 · 의견 부족` : `${signed(x.data.index)} · ${nf.format(x.data.relevant)}건`) : '');
  tile.filter(x => x.data.alert).append('circle').attr('cx', x => x.x1 - x.x0 - 12).attr('cy', 12).attr('r', 5).attr('fill', css('--critical'))
    .append('animate').attr('attributeName', 'opacity').attr('values', '1;.2;1').attr('dur', '1.4s').attr('repeatCount', 'indefinite');
  hover(tile, (ev, x) => showTip(ev, x.data.name, [[c.pos, '긍정', nf.format(x.data.positive)], [c.neu, '중립·혼합', nf.format(x.data.neutral + x.data.mixed)],
    [c.neg, '부정', nf.format(x.data.negative)], [null, '감성지수', x.data.thin ? '의견 부족' : signed(x.data.index)]]));
  const pick = (ev, x) => {
    setScope(state.facility === x.data.id ? {facility: null} : {facility: x.data.id, division: x.parent.data.name});
    const v = x.data;
    drill(ev, v.name, [[null, '감성지수', v.thin ? '의견 부족' : signed(v.index)]],
      byStatus(v.negative, v.positive, opinions(v), {facility: v.id}), ev.currentTarget);
  };
  tile.on('click', (ev, x) => pick(ev, x)).on('keydown', (ev, x) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); pick(ev, x); } });
}

/* ---------- facility × day heat map ---------- */
function renderHeat(d) {
  const c = colors(), box = $('#heat'); box.replaceChildren();
  const {dates, rows} = d.heat;
  if (!rows.length) return emptyNote(box, '해당 기간 의견이 없습니다.');
  const W = width(box), labelW = Math.min(118, W * .3), m = {t: 6, r: 6, b: 26, l: labelW};
  const cw = (W - m.l - m.r) / dates.length, ch = Math.max(18, Math.min(26, cw * 1.1)), H = m.t + m.b + ch * rows.length;
  const bal = balanceScale(c), max = d3.max(rows, r => d3.max(r.cells, x => x[0] + x[1])) || 1;
  const svg = d3.select(box).append('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img').attr('aria-label', '사업별 일자별 긍정·부정 열지도');
  rows.forEach((row, ri) => {
    svg.append('text').attr('class', 'lbl-2').attr('x', m.l - 8).attr('y', m.t + ri * ch + ch / 2 + 4).attr('text-anchor', 'end').text(row.name);
    row.cells.forEach(([neg, pos], di) => {
      const v = neg + pos;
      svg.append('rect').attr('class', 'heat-cell').attr('x', m.l + di * cw).attr('y', m.t + ri * ch).attr('width', Math.max(1, cw)).attr('height', ch).attr('rx', 3)
        .attr('fill', v ? bal((pos - neg) / v) : c.mid).attr('fill-opacity', v ? .35 + .65 * Math.sqrt(v / max) : .5)
        .on('pointermove', ev => showTip(ev, `${row.name} · ${md(dates[di])}`, [[c.neg, '부정', nf.format(neg)], [c.pos, '긍정', nf.format(pos)]]))
        .on('pointerleave', hideTip)
        .on('click', ev => drill(ev, `${row.name} · ${dotted(dates[di])}`, [], byStatus(neg, pos, null,
          {facility: row.id, start: dates[di], end: dates[di]})));
    });
  });
  const every = Math.ceil(dates.length / Math.max(3, Math.floor((W - m.l) / 46)));
  dates.forEach((dt, i) => { if (i % every === 0 || i === dates.length - 1) svg.append('text').attr('class', 'lbl-2').attr('x', m.l + i * cw + cw / 2).attr('y', H - 8).attr('text-anchor', 'middle').text(md(dt)); });
}

/* ---------- issue types: two donuts ---------- */
function donut(box, list, col, title, c, status) {
  const wrap = el('div'); wrap.append(el('h3', '', title)); box.append(wrap);
  if (!list.length) { wrap.append(el('p', 'empty', '의견 없음')); return; }
  const top = list.slice(0, 6), rest = d3.sum(list.slice(6), x => x[1]);
  if (rest) top.push(['기타', rest]);
  const S = 220, R = S / 2, total = d3.sum(top, x => x[1]);
  const shade = d3.scaleLinear().domain([0, top.length - 1 || 1]).range([col, d3.interpolateLab(col, c.surface)(.72)]).interpolate(d3.interpolateLab);
  const svg = d3.select(wrap).append('svg').attr('viewBox', `${-R} ${-R} ${S} ${S}`).attr('role', 'img').attr('aria-label', title);
  const arcs = d3.pie().value(x => x[1]).sort(null).padAngle(.02)(top);
  const arc = d3.arc().innerRadius(R * .58).outerRadius(R - 4).cornerRadius(4);
  const p = svg.selectAll('path').data(arcs).join('path').attr('class', 'pop').attr('fill', (_, i) => shade(i)).attr('stroke', c.surface).attr('stroke-width', 2);
  popOut(p, arc, 8);
  if (reduce()) p.attr('d', arc); else p.transition().duration(800).attrTween('d', a => { const i = d3.interpolate(a.startAngle, a.endAngle); return t => arc({...a, endAngle: i(t)}); });
  hover(p, (ev, a) => showTip(ev, a.data[0], [[shade(arcs.indexOf(a)), '글 수', nf.format(a.data[1])], [null, '비중', (a.data[1] / total * 100).toFixed(0) + '%']]));
  const label = ST[status], other = rest && top[top.length - 1];
  p.style('cursor', 'pointer').on('click', (ev, a) => drill(ev, `${label} · ${a.data[0]}`, [[null, '비중', (a.data[1] / total * 100).toFixed(0) + '%']],
    a.data === other ? [[`${label} 글 전체`, null, {status}]] : [[`‘${a.data[0]}’ ${label} 글`, a.data[1], {type: a.data[0], status}]]));
  const lead = top[0];
  svg.append('text').attr('text-anchor', 'middle').attr('y', -2).attr('font-size', 22).attr('font-weight', 800).attr('fill', c.text).text((lead[1] / total * 100).toFixed(0) + '%');
  svg.append('text').attr('text-anchor', 'middle').attr('y', 18).attr('class', 'lbl-2').text(lead[0]);
  const legend = el('div', 'legend'); legend.style.justifyContent = 'center';
  top.forEach(([name], i) => { const s = el('span'); const dot = el('i', 'dot'); dot.style.background = shade(i); s.append(dot, name); legend.append(s); });
  wrap.append(legend);
}
function renderTypes(d) {
  const c = colors(), box = $('#types'); box.replaceChildren();
  donut(box, d.types.negative, c.neg, '부정 의견의 이슈 유형', c, 'negative');
  donut(box, d.types.positive, c.pos, '긍정 의견의 평가 대상', c, 'positive');
}

/* ---------- road lollipop ---------- */
function renderRoads(d) {
  const c = colors(), box = $('#roads'); box.replaceChildren();
  const roads = (d.divisions.find(x => x.name === '도로관리') || {items: []}).items.filter(i => !NON_ROADS.has(i.id) && i.relevant)
    .sort((a, b) => (a.thin - b.thin) || (a.index ?? 0) - (b.index ?? 0));
  if (!roads.length) return emptyNote(box, '해당 기간 도로 관련 글이 없습니다.');
  const W = width(box), rowH = 26, m = {t: 18, r: 54, b: 24, l: 110}, H = m.t + m.b + rowH * roads.length;
  const x = d3.scaleLinear().domain([-100, 100]).range([m.l, W - m.r]);
  const size = d3.scaleSqrt().domain([0, d3.max(roads, r => r.positive + r.negative) || 1]).range([4, 13]);
  const bal = balanceScale(c);
  const svg = d3.select(box).append('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img').attr('aria-label', '도로 노선별 감성지수');
  for (const t of [-100, -50, 0, 50, 100]) {
    svg.append('line').attr('class', t ? 'grid-line' : 'zero-line').attr('x1', x(t)).attr('x2', x(t)).attr('y1', m.t - 6).attr('y2', H - m.b);
    svg.append('text').attr('class', 'lbl-2').attr('x', x(t)).attr('y', H - 6).attr('text-anchor', 'middle').text(signed(t));
  }
  roads.forEach((r, i) => {
    const y = m.t + i * rowH + rowH / 2, v = r.thin ? 0 : r.index, col = r.thin ? c.neu : bal(v / 100);
    svg.append('text').attr('class', 'lbl-2').attr('x', m.l - 10).attr('y', y + 4).attr('text-anchor', 'end').text(r.name);
    const line = svg.append('line').attr('x1', x(0)).attr('x2', x(0)).attr('y1', y).attr('y2', y).attr('stroke', col).attr('stroke-width', 3).attr('stroke-linecap', 'round');
    const dot = svg.append('circle').attr('cx', x(0)).attr('cy', y).attr('r', size(r.positive + r.negative)).attr('fill', col).attr('stroke', c.surface).attr('stroke-width', 2);
    const t = reduce() ? null : d3.transition().delay(i * 40).duration(700).ease(d3.easeCubicOut);
    (t ? line.transition(t) : line).attr('x2', x(v));
    (t ? dot.transition(t) : dot).attr('cx', x(v));
    svg.append('text').attr('class', 'lbl').attr('x', W - m.r + 8).attr('y', y + 4).text(r.thin ? '—' : signed(v));
    // The whole row, drawn last over its name, line and value, is the hit target.
    svg.append('rect').attr('class', 'hit-row').attr('x', 0).attr('y', y - rowH / 2).attr('width', W).attr('height', rowH)
      .on('pointermove', ev => showTip(ev, r.name, [[c.pos, '긍정', nf.format(r.positive)], [c.neg, '부정', nf.format(r.negative)], [null, '관련 글', nf.format(r.relevant)]]))
      .on('pointerleave', hideTip)
      .on('click', ev => drill(ev, r.name, [[null, '감성지수', r.thin ? '의견 부족' : signed(r.index)]],
        byStatus(r.negative, r.positive, opinions(r), {facility: r.id})));
  });
}

/* ---------- weekday rose ---------- */
function renderRose(d) {
  const c = colors(), box = $('#rose'); box.replaceChildren();
  const chans = ['news', 'blog', 'cafe'].filter(k => d.weekday[k]);
  $('#rose-legend').replaceChildren(...['news', 'blog', 'cafe'].map(k => { const s = el('span'); const i = el('i', 'dot'); i.style.background = c[k]; s.append(i, CH[k]); return s; }));
  if (!chans.length) return emptyNote(box, '해당 기간 관련 글이 없습니다.');
  const rows = WD.map((w, i) => ({w, i, ...Object.fromEntries(chans.map(k => [k, d.weekday[k][i][0]])), neg: d3.sum(chans, k => d.weekday[k][i][1])}));
  const W = width(box, 280), S = Math.min(W, 380), R = S / 2 - 26;
  const svg = d3.select(box).append('svg').attr('viewBox', `${-W / 2} ${-S / 2} ${W} ${S}`).attr('role', 'img').attr('aria-label', '요일별 채널 글 수');
  const stack = d3.stack().keys(chans)(rows);
  const y = d3.scaleRadial().domain([0, d3.max(rows, r => d3.sum(chans, k => r[k])) || 1]).range([R * .22, R]);
  const x = d3.scaleBand().domain(WD).range([0, 2 * Math.PI]).padding(.08);
  for (const t of y.ticks(3).slice(1)) svg.append('circle').attr('r', y(t)).attr('fill', 'none').attr('stroke', c.line).attr('stroke-dasharray', '2 3');
  const arc = d3.arc().innerRadius(s => y(s[0])).outerRadius(s => y(s[1])).startAngle(s => x(s.data.w)).endAngle(s => x(s.data.w) + x.bandwidth()).padAngle(.02).padRadius(R * .3).cornerRadius(3);
  stack.forEach(layer => {
    const p = svg.append('g').selectAll('path').data(layer).join('path').attr('class', 'pop').attr('fill', c[layer.key]).attr('stroke', c.surface).attr('stroke-width', 1);
    p.on('pointerenter.pop', function (ev, s) { const a = x(s.data.w) + x.bandwidth() / 2; d3.select(this).transition('pop').duration(180).attr('transform', `translate(${Math.sin(a) * 6},${-Math.cos(a) * 6})`); })
      .on('pointerleave.pop', function () { d3.select(this).transition('pop').duration(220).attr('transform', null); });
    if (reduce()) p.attr('d', arc); else p.transition().duration(800).delay((_, i) => i * 50).attrTween('d', s => { const i = d3.interpolate(s[0], s[1]); return t => arc(Object.assign([s[0], i(t)], {data: s.data})); });
    hover(p, (ev, s) => showTip(ev, `${s.data.w}요일`, [...chans.map(k => [c[k], CH[k], nf.format(s.data[k])]), [c.neg, '그중 부정', nf.format(s.data.neg)]]));
    p.style('cursor', 'pointer').on('click', (ev, s) => {
      const [all, neg] = d.weekday[layer.key][s.data.i];
      drill(ev, `${s.data.w}요일 · ${CH[layer.key]}`, [[c[layer.key], '관련 글', nf.format(all)]],
        [['부정 글', neg, {channel: layer.key, weekday: s.data.i, status: 'negative'}], ['전체 의견 글', null, {channel: layer.key, weekday: s.data.i, status: ''}]]);
    });
  });
  svg.selectAll('text.wd').data(WD).join('text').attr('class', 'lbl').attr('text-anchor', 'middle')
    .attr('transform', w => { const a = x(w) + x.bandwidth() / 2, rr = R + 14; return `translate(${Math.sin(a) * rr},${-Math.cos(a) * rr + 4})`; }).text(w => w);
}

/* ---------- bump chart of negative words ---------- */
function renderBump(d) {
  const c = colors(), box = $('#bump'); box.replaceChildren();
  const {buckets, words} = d.bump;
  if (!buckets.length || !words.length) return emptyNote(box, '순위 흐름은 7일 이상 기간에서 볼 수 있습니다.');
  const W = width(box), H = 360, m = {t: 62, r: 110, b: 24, l: 30};
  const x = d3.scalePoint().domain(d3.range(buckets.length)).range([m.l, W - m.r]).padding(.2);
  const y = d3.scalePoint().domain(d3.range(1, words.length + 1)).range([m.t, H - m.b]);
  const size = d3.scaleSqrt().domain([0, d3.max(words, w => d3.max(w.counts)) || 1]).range([3, 11]);
  const svg = d3.select(box).append('svg').attr('class', 'bump').attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img').attr('aria-label', '부정 키워드 순위 흐름');
  buckets.forEach((b, i) => svg.append('text').attr('class', 'lbl-2').attr('font-weight', 700).attr('x', x(i)).attr('y', 4).attr('text-anchor', 'middle').text(b));
  d3.range(1, words.length + 1).forEach(r => svg.append('text').attr('class', 'lbl-2').attr('x', m.l - 14).attr('y', y(r) + 4).attr('text-anchor', 'end').text(r));
  const tone = d3.scaleLinear().domain([0, words.length - 1]).range([c.neg, d3.interpolateLab(c.neg, c.neu)(.75)]).interpolate(d3.interpolateLab);
  const groups = words.map((w, wi) => {
    const g = svg.append('g').attr('class', 'bw');
    const pts = w.ranks.map((r, i) => r ? [x(i), y(r), w.counts[i], i] : null);
    const line = d3.line().defined(p => p).x(p => p[0]).y(p => p[1]).curve(d3.curveBumpX);
    const path = g.append('path').attr('class', 'bump-line').attr('d', line(pts)).attr('stroke', tone(wi));
    if (!reduce()) { const len = path.node().getTotalLength(); path.attr('stroke-dasharray', `${len} ${len}`).attr('stroke-dashoffset', len).transition().delay(wi * 80).duration(900).attr('stroke-dashoffset', 0); }
    g.selectAll('circle').data(pts.filter(Boolean)).join('circle').attr('class', 'bump-dot').attr('cx', p => p[0]).attr('cy', p => p[1]).attr('r', p => size(p[2])).attr('fill', tone(wi))
      .on('pointermove', (ev, p) => showTip(ev, w.word, [[tone(wi), buckets[p[3]], `${p[2]}건 · ${w.ranks[p[3]]}위`]])).on('pointerleave', hideTip)
      .on('click', (ev, p) => { const [a, b] = d.bump.ranges[p[3]];
        drill(ev, `‘${w.word}’ · ${buckets[p[3]]}`, [[tone(wi), '순위', `${w.ranks[p[3]]}위`]],
          [[`근거에 ‘${w.word}’가 나온 부정 글`, p[2], {q: w.word, by: 'word', status: 'negative', start: a, end: b}],
           ['기간 전체에서 보기', w.total, {q: w.word, by: 'word', status: 'negative'}]]); });
    // Every circle carries its word: bold where a run ends, lighter where the line goes on.
    pts.forEach((p, i) => {
      if (!p) return;
      const end = !pts[i + 1];
      g.append('text').attr('class', end ? 'lbl' : 'lbl-2').attr('x', p[0] + size(p[2]) + 5).attr('y', p[1] - (end ? -4 : 7))
        .style('paint-order', 'stroke').style('stroke', c.surface).style('stroke-width', '4px').style('cursor', 'pointer').text(w.word)
        .on('click', ev => drill(ev, `‘${w.word}’`, [[tone(wi), '기간 합계', nf.format(w.total) + '건']],
          [[`근거에 ‘${w.word}’가 나온 부정 글`, w.total, {q: w.word, by: 'word', status: 'negative'}]]));
    });
    return g;
  });
  groups.forEach((g, i) => g.on('pointerenter', () => groups.forEach((o, j) => o.classed('dim', j !== i))).on('pointerleave', () => groups.forEach(o => o.classed('dim', false))));
}

/* ---------- time story ---------- */
function renderStory(d) {
  const c = colors(), box = $('#story'); box.replaceChildren();
  $('#story-legend').replaceChildren(...[[c.neg, '부정'], [c.pos, '긍정'], [c.neu, '혼합']].map(([col, t]) => { const s = el('span'); const i = el('i', 'dot'); i.style.background = col; s.append(i, t); return s; }));
  const items = d.timeline;
  if (!items.length) return emptyNote(box, '해당 기간 의견 글이 없습니다.');
  const dates = d.heat.dates, byDay = d3.group(items, p => p.date);
  const W = width(box), m = {t: 10, r: 8, b: 26, l: 8}, colW = (W - m.l - m.r) / dates.length;
  const dotR = Math.max(3, Math.min(6, colW / 4)), gap = dotR * 2 + 2, perCol = Math.max(1, Math.floor((colW - 2) / gap));
  const maxStack = Math.min(16, d3.max(dates, dt => Math.ceil((byDay.get(dt) || []).length / perCol)) || 1);
  const H = m.t + m.b + maxStack * gap + 18;
  const order = {negative: 0, mixed: 1, positive: 2};
  const fill = {negative: c.neg, positive: c.pos, mixed: c.neu};
  const svg = d3.select(box).append('svg').attr('viewBox', `0 0 ${W} ${H}`).attr('role', 'img').attr('aria-label', '날짜별 의견 글 타임스토리');
  dates.forEach((dt, di) => {
    const x0 = m.l + di * colW;
    svg.append('rect').attr('class', 'story-day').attr('x', x0 + 1).attr('y', m.t).attr('width', Math.max(1, colW - 2)).attr('height', H - m.t - m.b).attr('rx', 6).attr('opacity', di % 2 ? .5 : 1);
    const list = (byDay.get(dt) || []).sort((a, b) => order[a.status] - order[b.status]);
    const shown = list.slice(0, maxStack * perCol);
    shown.forEach((p, i) => {
      const col = i % perCol, row = Math.floor(i / perCol);
      const cx = x0 + (colW - perCol * gap) / 2 + col * gap + gap / 2, cy = H - m.b - 6 - row * gap - dotR;
      const dot = svg.append('circle').attr('class', 'story-dot').attr('cx', cx).attr('cy', reduce() ? cy : H - m.b).attr('r', dotR).attr('fill', fill[p.status])
        .attr('opacity', reduce() ? 1 : 0);
      if (!reduce()) dot.transition().delay(di * 30 + row * 25).duration(500).ease(d3.easeBackOut).attr('cy', cy).attr('opacity', 1);
      dot.on('pointermove', ev => showTip(ev, p.title || '제목 없음', [[fill[p.status], ST[p.status], `${p.facility} · ${CH[p.channel]}`]], p.evidence ? `“${p.evidence}”` : ''))
        .on('pointerleave', hideTip)
        .on('click', () => { const u = safeUrl(p.url); if (u) window.open(u, '_blank', 'noopener,noreferrer'); });
    });
    if (list.length > shown.length) svg.append('text').attr('class', 'lbl-2').attr('x', x0 + colW / 2).attr('y', m.t + 12).attr('text-anchor', 'middle').text(`+${list.length - shown.length}`);
  });
  const every = Math.ceil(dates.length / Math.max(3, Math.floor(W / 60)));
  dates.forEach((dt, i) => { if (i % every === 0 || i === dates.length - 1) svg.append('text').attr('class', 'lbl-2').attr('x', m.l + i * colW + colW / 2).attr('y', H - 8).attr('text-anchor', 'middle').text(md(dt)); });
}

function renderNotes(d) {
  const n = $('#notes'); n.replaceChildren();
  const lines = [
    ['자료', '네이버 검색 API(카페·블로그·뉴스)의 제목·요약. 원문 본문은 수집하지 않습니다.'],
    ['판정', '규칙 기반 분류기(local/rules-v7). 판정 규칙마다 정답 표본에서 맞은 비율을 재어 신뢰도(높음 60% 이상·보통 40% 이상·낮음)를 매깁니다.'],
    ['기준', d.confident ? '“확실한 부정 의견만”이 켜져 있어 신뢰도 낮은 부정·혼합 판정은 보류로 셉니다. 긍정 판정은 아직 기준을 넘는 규칙이 없어 모두 포함합니다. 부정 급증 경보는 항상 이 기준으로 셉니다.'
                       : '모든 판정을 포함합니다. 신뢰도 낮은 부정 판정은 오판이 많으니 원문 글 목록에서 근거를 확인하세요.'],
    ['집계', `블로그 작성일·뉴스 제공일 기준. 의견(긍정+부정)이 ${d.rules.thin}건 미만인 사업은 감성지수를 표시하지 않습니다. 날짜를 알 수 없는 카페 의견 ${nf.format(d.cafe_total)}건은 기간 집계에서 빠집니다.`],
    ['경보', `기준일 부정 ${d.rules.alert_min}건 이상이면서 직전 7일 평균의 ${d.rules.alert_ratio}배 이상인 사업.`],
  ];
  for (const [k, v] of lines) { const p = el('div'); p.append(el('b', '', k + ' '), v); n.append(p); }
}

/* ---------- hero particles ---------- */
function heroFx() {
  const canvas = $('#hero-fx'); if (!canvas) return;
  const ctx = canvas.getContext('2d'); let pts = [], w = 0, h = 0, raf = 0;
  const size = () => {
    const r = canvas.getBoundingClientRect(), dpr = Math.min(2, devicePixelRatio || 1);
    w = r.width; h = r.height; canvas.width = w * dpr; canvas.height = h * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    pts = d3.range(Math.round(w * h / 9000)).map(() => ({x: Math.random() * w, y: Math.random() * h, vx: (Math.random() - .5) * .25, vy: (Math.random() - .5) * .25, r: Math.random() * 1.6 + .6}));
  };
  const draw = () => {
    ctx.clearRect(0, 0, w, h);
    for (const p of pts) {
      p.x = (p.x + p.vx + w) % w; p.y = (p.y + p.vy + h) % h;
      ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2); ctx.fillStyle = 'rgba(255,255,255,.55)'; ctx.fill();
    }
    for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) {
      const a = pts[i], b = pts[j], dd = Math.hypot(a.x - b.x, a.y - b.y);
      if (dd < 110) { ctx.strokeStyle = `rgba(255,255,255,${.16 * (1 - dd / 110)})`; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
    }
    if (!reduce()) raf = requestAnimationFrame(draw);
  };
  size(); draw();
  addEventListener('resize', () => { cancelAnimationFrame(raf); size(); draw(); });
}

/* ---------- controls ---------- */
function setScope(patch) {
  Object.assign(state, patch);
  if (state.facility && !patch.division && state.data) {
    const div = state.data.divisions.find(x => x.items.some(i => i.id === state.facility));
    state.division = div ? div.name : state.division;
  }
  history.replaceState(null, '', '/monitor?' + scopeQuery());
  load();
}
document.querySelectorAll('.segmented button').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('.segmented button').forEach(x => x.setAttribute('aria-checked', String(x === b)));
  // A preset counts back from the reference day; the calendar shows it as a ready-made range.
  state.days = +b.dataset.days; state.start = state.end = null;
  if (cal.open && state.data) { const ref = state.data.reference; cal.sel = [addDays(ref, 1 - state.days), ref]; cal.view = monthOf(ref); drawCalendar(); }
  setScope({});
}));
$('#clear-facility').addEventListener('click', () => setScope({facility: null, division: null, channel: null}));
// Spotlight that follows the pointer inside a card.
document.addEventListener('pointermove', ev => {
  const card = ev.target.closest && ev.target.closest('.card');
  if (!card) return;
  const r = card.getBoundingClientRect();
  card.style.setProperty('--mx', `${ev.clientX - r.left}px`); card.style.setProperty('--my', `${ev.clientY - r.top}px`);
}, {passive: true});
let resizeTimer, lastWidth = innerWidth;
addEventListener('resize', () => {
  if (Math.abs(innerWidth - lastWidth) < 40) return;
  lastWidth = innerWidth; clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => state.data && render(state.data), 200);
});
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => state.data && render(state.data));

const params = new URLSearchParams(location.search);
state.facility = params.get('facility');
state.confident = params.get('confident') !== '0';
$('#confident').checked = state.confident;
$('#confident').addEventListener('change', e => setScope({confident: e.target.checked}));
if (/^\d{4}-\d{2}-\d{2}$/.test(params.get('start') || '') && /^\d{4}-\d{2}-\d{2}$/.test(params.get('end') || '')) {
  state.start = params.get('start'); state.end = params.get('end');
}
state.division = params.get('division');
state.channel = ['news', 'blog', 'cafe'].includes(params.get('channel')) ? params.get('channel') : null;
if ([1, 7, 14, 30].includes(+params.get('days'))) {
  state.days = +params.get('days');
  document.querySelectorAll('.segmented button').forEach(x => x.setAttribute('aria-checked', String(+x.dataset.days === state.days)));
}

/* ---------- date range picker ---------- */
// Dates are ISO strings (YYYY-MM-DD) throughout; arithmetic goes through UTC to avoid DST shifts.
const dotted = iso => iso.replaceAll('-', '.');
const toDate = iso => new Date(iso + 'T00:00:00Z');
const toIso = dt => dt.toISOString().slice(0, 10);
const addDays = (iso, n) => { const dt = toDate(iso); dt.setUTCDate(dt.getUTCDate() + n); return toIso(dt); };
const spanDays = (a, b) => Math.round((toDate(b) - toDate(a)) / 864e5) + 1;
const monthOf = iso => iso.slice(0, 7) + '-01';
const addMonths = (first, n) => { const dt = toDate(first); dt.setUTCMonth(dt.getUTCMonth() + n); return toIso(dt); };
const cal = {open: false, view: null, sel: null, anchor: null, pending: false, dragging: false};

function openCalendar() {
  const d = state.data; if (!d || d.empty) return;
  cal.open = true; cal.sel = [d.start, d.end]; cal.anchor = null; cal.pending = false;
  cal.view = monthOf(d.end);
  $('#date-pop').hidden = false; $('#date-btn').setAttribute('aria-expanded', 'true');
  drawCalendar();
}
function closeCalendar() {
  cal.open = false; cal.dragging = false;
  $('#date-pop').hidden = true; $('#date-btn').setAttribute('aria-expanded', 'false');
}
// The day buttons are built only when the calendar opens or the month changes. Picking days just
// repaints classes, so the button under the pointer is never replaced between press and release.
function drawCalendar() {
  const d = state.data, box = $('#cal-months'); box.replaceChildren();
  // Two months: the one before the view month and the view month itself.
  for (const first of [addMonths(cal.view, -1), cal.view]) {
    const wrap = el('div', 'cal-month');
    const [y, m] = first.split('-').map(Number);
    wrap.append(el('h4', '', `${y}년 ${m}월`));
    const grid = el('div', 'cal-grid');
    ['일', '월', '화', '수', '목', '금', '토'].forEach((w, i) => grid.append(el('span', 'cal-wd' + (i === 0 ? ' sun' : i === 6 ? ' sat' : ''), w)));
    const lead = toDate(first).getUTCDay();
    for (let i = 0; i < lead; i++) grid.append(el('span', 'cal-day blank'));
    for (let day = first; day.slice(0, 7) === first.slice(0, 7); day = addDays(day, 1)) {
      const b = el('button', 'cal-day'); b.type = 'button'; b.dataset.day = day;
      b.append(el('span', '', String(+day.slice(8))));
      b.disabled = day > d.reference || day < d.earliest;
      if (day === d.reference) { b.classList.add('ref'); b.title = '기준일(수집일 전날)'; }
      grid.append(b);
    }
    wrap.append(grid); box.append(wrap);
  }
  $('#cal-prev').disabled = addMonths(cal.view, -1) <= monthOf(d.earliest);
  $('#cal-next').disabled = cal.view >= monthOf(d.reference);
  paintCalendar();
}
function paintCalendar() {
  const d = state.data;
  const [lo, hi] = cal.sel ? (cal.sel[0] <= cal.sel[1] ? cal.sel : [cal.sel[1], cal.sel[0]]) : [null, null];
  for (const b of $('#cal-months').querySelectorAll('.cal-day[data-day]')) {
    const day = b.dataset.day;
    b.classList.toggle('in', !!lo && day >= lo && day <= hi);
    b.classList.toggle('start', day === lo);
    b.classList.toggle('end', day === hi);
  }
  const n = lo ? spanDays(lo, hi) : 0, tooLong = n > d.max_span;
  $('#cal-range').textContent = lo ? (lo === hi ? dotted(lo) : `${dotted(lo)} – ${dotted(hi)}`) : '—';
  $('#cal-note').textContent = !lo ? '' : cal.pending ? ' · 종료일을 고르세요' : tooLong ? ` · 최대 ${d.max_span}일까지 볼 수 있습니다` : ` · ${n}일`;
  $('#cal-apply').disabled = !lo || cal.pending || tooLong;
}
function dayFrom(ev) { const b = ev.target.closest && ev.target.closest('.cal-day'); return b && !b.disabled && b.dataset.day ? b.dataset.day : null; }
$('#cal-months').addEventListener('pointerdown', ev => {
  const day = dayFrom(ev); if (!day) return;
  ev.preventDefault();
  if (cal.pending) { cal.sel = [cal.anchor, day]; cal.pending = false; }
  else { cal.anchor = day; cal.sel = [day, day]; cal.pending = true; cal.dragging = true; }
  paintCalendar();
});
$('#cal-months').addEventListener('pointerover', ev => {
  const day = dayFrom(ev); if (!day || !cal.pending) return;
  cal.sel = [cal.anchor, day]; paintCalendar();
});
addEventListener('pointerup', ev => {
  if (!cal.dragging) return;
  cal.dragging = false;
  const day = dayFrom(ev);
  // Releasing on another day finishes a drag; releasing where it started waits for a second click.
  if (day && day !== cal.anchor) { cal.sel = [cal.anchor, day]; cal.pending = false; paintCalendar(); }
});
$('#date-btn').addEventListener('click', () => cal.open ? closeCalendar() : openCalendar());
$('#cal-prev').addEventListener('click', () => { cal.view = addMonths(cal.view, -1); drawCalendar(); });
$('#cal-next').addEventListener('click', () => { cal.view = addMonths(cal.view, 1); drawCalendar(); });
$('#cal-cancel').addEventListener('click', closeCalendar);
$('#cal-apply').addEventListener('click', () => {
  const [a, b] = cal.sel[0] <= cal.sel[1] ? cal.sel : [cal.sel[1], cal.sel[0]];
  const ref = state.data.reference, preset = [1, 7, 14, 30].find(n => b === ref && spanDays(a, b) === n);
  // A range that matches a preset goes back to the preset, so it keeps following the daily collection.
  if (preset) { state.days = preset; state.start = state.end = null; } else { state.start = a; state.end = b; }
  closeCalendar();
  setScope({});
});
// The calendar redraws while a day is pressed, so the pressed node may already be detached here;
// the event path recorded at dispatch still says whether the press began inside the picker.
document.addEventListener('pointerdown', ev => {
  if (cal.open && !ev.composedPath().some(n => n.classList && n.classList.contains('date-picker'))) closeCalendar();
});
document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && cal.open) { closeCalendar(); $('#date-btn').focus(); } });

/* ---------- auto refresh after the daily collection ---------- */
// The page asks only for the last collection time; a full reload happens when it changes.
const STAMP_EVERY = 5 * 60 * 1000;
function toast(text) {
  let t = document.querySelector('.toast');
  if (!t) { t = document.createElement('div'); t.className = 'toast'; t.setAttribute('role', 'status'); document.body.append(t); }
  t.textContent = text; t.classList.add('show');
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.classList.remove('show'), 6000);
}
async function checkStamp(current, reload) {
  try {
    const res = await fetch('/api/monitor/stamp', {cache: 'no-store'});
    const {last_collected_at: last} = await res.json();
    if (last && current() && last !== current()) {
      await reload();
      const when = new Intl.DateTimeFormat('ko-KR', {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'Asia/Seoul'}).format(new Date(last));
      toast(`새 수집 자료(${when})를 반영했습니다`);
    }
  } catch { /* the server may be restarting; try again next time */ }
}
function watchCollection(current, reload) {
  setInterval(() => { if (document.visibilityState === 'visible') checkStamp(current, reload); }, STAMP_EVERY);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') checkStamp(current, reload); });
}

heroFx();
load();
watchCollection(() => state.data && state.data.last_collected_at, load);
