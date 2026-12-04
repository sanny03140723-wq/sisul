'use strict';
/* Original-post list for the monitoring dashboard. Post text is always set with textContent. */
const $ = s => document.querySelector(s);
const nf = new Intl.NumberFormat('ko-KR');
const CH = {news: '뉴스', blog: '블로그', cafe: '카페'};
const ST = [['positive', '긍정'], ['negative', '부정'], ['mixed', '혼합'], ['neutral', '중립'], ['', '전체']];
const WD = ['월', '화', '수', '목', '금', '토', '일'];
const params = new URLSearchParams(location.search);
const state = {days: [1, 7, 14, 30].includes(+params.get('days')) ? +params.get('days') : 14, facility: params.get('facility') || '',
               status: params.has('status') ? params.get('status') : 'negative', channel: params.get('channel') || '', division: params.get('division') || '', start: params.get('start') || '', end: params.get('end') || '', confident: params.get('confident') !== '0', page: 1, request: 0,
               // Conditions a dashboard chart can open the list with; `back` is the dashboard view it came from.
               q: params.get('q') || '', by: params.get('by') === 'word' ? 'word' : '', type: params.get('type') || '',
               weekday: /^[0-6]$/.test(params.get('weekday') || '') ? params.get('weekday') : '', back: params.get('back')};
const dotted = s => s.replaceAll('-', '.');

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = text;
  return n;
}
function safeUrl(u) { try { const x = new URL(u); return ['http:', 'https:'].includes(x.protocol) ? x.href : null; } catch { return null; } }

function syncUrl() {
  const q = new URLSearchParams({days: state.days, status: state.status});
  if (!state.confident) q.set('confident', '0');
  if (state.start && state.end) { q.set('start', state.start); q.set('end', state.end); }
  if (state.facility) q.set('facility', state.facility);
  else if (state.division) q.set('division', state.division);
  if (state.channel) q.set('channel', state.channel);
  for (const k of ['q', 'by', 'type', 'weekday']) if (state[k]) q.set(k, state[k]);
  if (state.back !== null) q.set('back', state.back);
  history.replaceState(null, '', '/monitor/posts?' + q);
  if (state.back !== null) { $('#back-link').href = '/monitor?' + state.back; return; }
  const back = new URLSearchParams({days: state.days});
  if (!state.confident) back.set('confident', '0');
  if (state.start && state.end) { back.set('start', state.start); back.set('end', state.end); }
  if (state.facility) back.set('facility', state.facility);
  else if (state.division) back.set('division', state.division);
  if (state.channel) back.set('channel', state.channel);
  $('#back-link').href = '/monitor?' + back;
}

async function load() {
  const id = ++state.request;
  syncUrl();
  const q = new URLSearchParams({days: state.days, page: state.page, confident: state.confident ? '1' : '0'});
  if (state.start && state.end) { q.set('start', state.start); q.set('end', state.end); }
  for (const k of ['facility', 'status', 'channel', 'q', 'by', 'type', 'weekday']) if (state[k]) q.set(k, state[k]);
  if (!state.facility && state.division) q.set('division', state.division);
  try {
    const res = await fetch('/api/monitor/posts?' + q);
    const d = await res.json();
    if (id !== state.request) return;
    if (!res.ok || d.error) throw new Error(d.error || '조회 실패');
    state.last = d.last_collected_at;
    render(d);
  } catch (err) {
    $('#period').textContent = '목록을 불러오지 못했습니다. ' + err.message;
  }
}

function render(d) {
  if (d.empty) { $('#period').textContent = '아직 저장된 판정이 없습니다.'; return; }
  $('#period').textContent = `${d.start.replaceAll('-', '.')} – ${d.end.replaceAll('-', '.')} · ${d.days}일 · 블로그 작성일·뉴스 제공일 기준`;
  renderActive(d);
  const tabs = $('#status-tabs'); tabs.replaceChildren();
  const all = Object.values(d.counts).reduce((a, b) => a + b, 0);
  for (const [key, label] of ST) {
    const b = el('button', 'tab'); b.type = 'button'; b.dataset.status = key;
    b.setAttribute('aria-pressed', String(state.status === key));
    b.append(label, el('span', 'n', nf.format(key ? d.counts[key] || 0 : all)));
    b.addEventListener('click', () => { state.status = key; state.page = 1; load(); });
    tabs.append(b);
  }
  const list = $('#list'); list.replaceChildren();
  if (!d.rows.length) list.append(el('p', 'empty', state.q ? `‘${state.q}’ 검색 결과가 없습니다. 검색 범위나 기간을 바꿔 보세요.` : '조건에 맞는 글이 없습니다.'));
  for (const p of d.rows) list.append(card(p));
  const pages = Math.max(1, Math.ceil(d.total / d.size));
  $('#page-info').textContent = `${nf.format(d.page)} / ${nf.format(pages)} 쪽 · ${nf.format(d.total)}건`;
  $('#prev').disabled = d.page <= 1;
  $('#next').disabled = d.page >= pages;
}

function card(p) {
  const a = el('article', 'post');
  const meta = el('div', 'post-meta');
  meta.append(el('span', 'tag ' + p.status, ST.find(s => s[0] === p.status)[1]), el('b', '', p.facility), el('span', '', CH[p.channel] || p.channel),
              el('span', '', p.date.replaceAll('-', '.')));
  if (p.confidence) { const c = el('span', 'conf ' + p.confidence, '신뢰도 ' + {high: '높음', medium: '보통', low: '낮음'}[p.confidence]);
    c.title = '이 판정 규칙이 이 채널에서 정답 표본과 맞은 비율 기준'; meta.append(c); }
  const h = el('h3'), url = safeUrl(p.url);
  if (url) { const link = el('a'); link.append(...marked(p.title || '제목 없음')); link.href = url; link.target = '_blank'; link.rel = 'noopener noreferrer'; h.append(link); }
  else h.append(...marked(p.title || '제목 없음'));
  a.append(meta, h);
  if (p.evidence) { const quote = el('p', 'quote ' + p.status); quote.append('“', ...marked(p.evidence), '”'); a.append(quote); }
  // A title-and-summary search may match outside the quoted evidence: show the summary too.
  const found = t => state.q && t.toLowerCase().includes(state.q.trim().toLowerCase());
  if (p.snippet && (!p.evidence || (state.q && !state.by && !found(p.evidence) && !found(p.title || '')))) {
    const sn = el('p', 'snippet'); sn.append(...marked(p.snippet)); a.append(sn);
  }
  if (p.reason) a.append(el('span', 'reason', p.reason));
  a.append(reviewBar(p));
  return a;
}

/* Text nodes with the search word wrapped in <mark>; never HTML. */
function marked(text) {
  const word = state.q.trim();
  if (!word) return [text];
  const out = [], low = text.toLowerCase(), w = word.toLowerCase();
  let i = 0, j;
  while ((j = low.indexOf(w, i)) !== -1) {
    if (j > i) out.push(text.slice(i, j));
    out.push(el('mark', '', text.slice(j, j + w.length)));
    i = j + w.length;
  }
  if (i < text.length) out.push(text.slice(i));
  return out;
}

/* ---------- conditions a chart opened the list with, each removable ---------- */
function renderActive(d) {
  const box = $('#active'), items = [];
  const drop = patch => () => { Object.assign(state, patch); state.page = 1; syncSearch(); load(); };
  if (state.start && state.end) items.push([`기간 ${state.start === state.end ? dotted(state.start) : dotted(state.start) + ' – ' + dotted(state.end)}`, drop({start: '', end: ''})]);
  if (!state.facility && state.division) items.push([`사업 분야 ${state.division}`, drop({division: ''})]);
  if (state.weekday) items.push([`${WD[+state.weekday]}요일`, drop({weekday: ''})]);
  if (state.type) items.push([`이슈 유형 ${state.type}`, drop({type: ''})]);
  if (state.q) items.push([state.by ? `판정 근거 단어 ‘${state.q}’` : `검색 ‘${state.q}’`, drop({q: '', by: ''})]);
  box.hidden = !items.length;
  box.replaceChildren();
  if (!items.length) return;
  box.append(el('span', 'active-label', '적용된 조건'));
  for (const [label, remove] of items) {
    const b = el('button', 'cond'); b.type = 'button'; b.title = '이 조건 해제';
    b.append(label, el('i', '', '✕')); b.addEventListener('click', remove); box.append(b);
  }
  if (items.length > 1) {
    const all = el('button', 'cond-clear', '모두 해제'); all.type = 'button';
    all.addEventListener('click', drop({start: '', end: '', division: '', weekday: '', type: '', q: '', by: ''}));
    box.append(all);
  }
}
function syncSearch() {
  $('#q').value = state.q; $('#by').value = state.by;
  document.querySelectorAll('.segmented button').forEach(b => b.setAttribute('aria-checked', String(!state.start && +b.dataset.days === state.days)));
}

/* ---------- reviewer corrections ---------- */
const FIX = [['positive', '긍정'], ['negative', '부정'], ['neutral', '중립'], ['mixed', '혼합'], ['irrelevant', '무관']];
const LABEL = Object.fromEntries([...ST.filter(x => x[0]), ['irrelevant', '무관'], ['held', '보류']]);
function reviewBar(p) {
  // The offline preview is read-only: no correction buttons.
  if (window.OPINION_SNAPSHOT) return document.createDocumentFragment();
  const bar = el('div', 'review');
  if (p.reviewed) {
    const badge = el('span', 'reviewed', `✓ 검수됨 · 규칙 판정은 ${LABEL[p.judged] || p.judged}`);
    const undo = el('button', 'link-btn', '되돌리기'); undo.type = 'button';
    undo.addEventListener('click', () => save(p, null, bar));
    bar.append(badge, undo);
    return bar;
  }
  const open = el('button', 'link-btn', '판정 고치기'); open.type = 'button';
  open.addEventListener('click', () => {
    bar.replaceChildren(el('span', 'review-q', '실제 판정은?'));
    for (const [key, label] of FIX) {
      const b = el('button', 'fix ' + key, label); b.type = 'button';
      b.disabled = key === p.status;
      b.addEventListener('click', () => save(p, key, bar));
      bar.append(b);
    }
    const cancel = el('button', 'link-btn', '취소'); cancel.type = 'button';
    cancel.addEventListener('click', () => bar.replaceWith(reviewBar(p)));
    bar.append(cancel);
  });
  bar.append(open);
  return bar;
}
async function save(p, status, bar) {
  bar.querySelectorAll('button').forEach(b => { b.disabled = true; });
  try {
    const res = await fetch('/api/corrections', {method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({facility_id: p.facility_id, key: p.key, status})});
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || '저장 실패');
    toast(status ? `${p.facility} 판정을 ‘${LABEL[status]}’(으)로 고쳤습니다` : '규칙 판정으로 되돌렸습니다');
    load();
  } catch (err) {
    toast('저장하지 못했습니다. ' + err.message);
    bar.querySelectorAll('button').forEach(b => { b.disabled = false; });
  }
}

async function facilities() {
  try {
    const res = await fetch('/api/facilities?q=');
    const d = await res.json();
    const sel = $('#facility');
    for (const f of d.facilities) { const o = el('option', '', f.name); o.value = f.id; sel.append(o); }
    sel.value = state.facility;
  } catch { /* the list still works without the facility filter */ }
}

document.querySelectorAll('.segmented button').forEach(b => {
  b.setAttribute('aria-checked', String(!state.start && +b.dataset.days === state.days));
  b.addEventListener('click', () => {
    document.querySelectorAll('.segmented button').forEach(x => x.setAttribute('aria-checked', String(x === b)));
    state.days = +b.dataset.days; state.start = state.end = ''; state.page = 1; load();
  });
});
$('#confident').checked = state.confident;
$('#confident').addEventListener('change', e => { state.confident = e.target.checked; state.page = 1; load(); });
$('#channel').value = state.channel;
$('#channel').addEventListener('change', e => { state.channel = e.target.value; state.page = 1; load(); });
$('#facility').addEventListener('change', e => { state.facility = e.target.value; state.division = ''; state.page = 1; load(); });
$('#search').addEventListener('submit', ev => {
  ev.preventDefault();
  state.q = $('#q').value.trim().slice(0, 40); state.by = state.q ? $('#by').value : ''; state.page = 1; load();
});
$('#q').addEventListener('search', () => { if (!$('#q').value && state.q) { state.q = ''; state.by = ''; state.page = 1; load(); } });
syncSearch();
$('#prev').addEventListener('click', () => { state.page = Math.max(1, state.page - 1); load(); scrollTo({top: 0}); });
$('#next').addEventListener('click', () => { state.page += 1; load(); scrollTo({top: 0}); });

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

facilities();
load();
watchCollection(() => state.last, load);
