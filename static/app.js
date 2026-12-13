const $ = (id) => document.getElementById(id);
const cssv = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const C = () => ({ mut: cssv('--mut'), grid: cssv('--grid'), fg: cssv('--fg') });
function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem('theme', t); } catch (e) { /* ignorat */ }
  $('theme').textContent = t === 'dark' ? '☀️' : '🌙';
  document.querySelector('meta[name=theme-color]').content = cssv('--bg');
}
const pad = (n) => String(n).padStart(2, '0');
const fmtT = (ts) => { const d = new Date(ts * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const fmtD = (ts) => { const d = new Date(ts * 1000); return `${pad(d.getDate())}.${pad(d.getMonth() + 1)}`; };
const fmtDF = (d) => `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()}`;
const fmtDT = (ts) => `${fmtD(ts)} ${fmtT(ts)}`;
const fmtDur = (s) => { const m = Math.round(s / 60); if (m < 1) return s < 5 ? '0 min' : '<1 min'; return m < 60 ? `${m} min` : `${Math.floor(m / 60)}h${pad(m % 60)}min`; };

let TH = null;
try { TH = localStorage.getItem('th'); } catch (e) { /* ignorat */ }
async function api(path, opt) {
  const r = await fetch(path, { ...opt, headers: { ...(opt && opt.headers), 'X-Lang': LANG, ...(TH ? { 'X-Th': TH } : {}) } });
  if (r.status === 401) { location.href = '/login.html'; throw new Error('401'); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || r.statusText);
  return j;
}
const post = (p, body, method = 'POST') => api(p, { method, headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });

function tickClock() {
  const d = new Date();
  $('clock').textContent = `${fmtDF(d)} · ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
tickClock(); setInterval(tickClock, 5000);
applyTheme(document.documentElement.dataset.theme || 'dark');
$('theme').onclick = () => {
  applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  Chart.defaults.color = C().mut;
  loadAll();
};

// ------------------------------------------------------------ stare curentă
// S15 = cod, ca în aplicația mobilă (±2 °C = 4 e dedus, neconfirmat)
const HYST = [[1, '± 0.25 °C'], [0, '± 0.5 °C'], [2, '± 1 °C'], [3, '± 1.5 °C'], [4, '± 2 °C'], [134, 'TPI: 6 on/off cycles / h'], [137, 'TPI: 9 on/off cycles / h']];
let st = null, editing = false, revertTimer = null;
const REVERT_MS = 8000;
function armRevert() {
  editing = true;
  clearTimeout(revertTimer);
  revertTimer = setTimeout(() => {
    editing = false;
    if (st) { $('spin').value = st.setpoint.toFixed(1); say(T('Modificare anulată: temperatura a revenit la valoarea din termostat.'), 'ok'); }
  }, REVERT_MS);
}
function disarmRevert() { clearTimeout(revertTimer); editing = false; }
let toastT;
function say(t, cls = '') {
  $('msg').textContent = t; $('msg').className = 'msg ' + cls;
  const el = $('toast');
  if (!t) { el.style.display = 'none'; return; }
  el.textContent = t;
  el.style.color = cls === 'err' ? '#ff8787' : cls === 'ok' ? '#69db7c' : C().fg;
  el.style.display = 'block';
  clearTimeout(toastT);
  if (cls) toastT = setTimeout(() => (el.style.display = 'none'), cls === 'err' ? 12000 : 6000);
}

function showTh(t) {
  const el = $('thline');
  if (!t) { el.hidden = true; return; }
  el.hidden = false;
  el.innerHTML = `🌡 <b>${esc(t.name)}</b>${t.dev_id ? `<code>ID ${esc(t.dev_id)}</code>` : ''}`;
}
// Programul orar e deschis doar în modul Program; se (re)deschide singur când termostatul trece în Program
let lastMode, lastTh;
function syncSchedCard(s) {
  const det = $('schedet'), tag = $('schedtag');
  if (!det || !s.available || !s.mode) return;
  const th = s.thermostat && s.thermostat.id;
  if (s.mode !== lastMode || th !== lastTh) { det.open = s.mode === 'auto'; lastMode = s.mode; lastTh = th; }
  tag.textContent = s.mode === 'auto' ? '' : s.mode === 'manual' ? T('inactiv: mod Manual') : T('inactiv: mod vară');
  tag.style.display = tag.textContent ? '' : 'none';
}
$('schedet').addEventListener('toggle', () => { if ($('schedet').open && ![0, 1, 2, 3, 4, 5, 6].some((i) => sch && schDraft && dirtyDay(i))) loadSchedule(); });

function renderState(s) {
  st = s;
  showTh(s.thermostat);
  syncSchedCard(s);
  if (!s.available) { $('foot').textContent = T('Încă nu există citiri.') + ' ' + (s.error || ''); return; }
  $('temp').textContent = s.temp.toFixed(1);
  $('spnow').textContent = s.setpoint.toFixed(1);
  $('heat').textContent = s.heating ? T('🔥 Centrala funcționează') : T('Centrala oprită');
  $('heat').className = 'badge' + (s.heating ? ' on' : '');
  $('now').classList.toggle('heating', !!s.heating);
  $('mode').checked = s.mode_on;
  $('modelabel').textContent = s.mode_on ? T('Mod iarnă · încălzire activă') : T('Mod vară · încălzire oprită');
  $('seg').style.display = s.mode_on ? 'flex' : 'none';
  document.querySelectorAll('#seg button').forEach((b) => b.classList.toggle('sel', b.dataset.m === s.mode));
  $('hold').style.display = s.hold ? 'inline-block' : 'none';
  const bh = s.boost_hours || 0;
  $('boostoff').style.display = bh ? 'none' : 'block';
  $('booston').style.display = bh ? 'block' : 'none';
  $('boostleft').textContent = T('Boost activ: încă {h} h', { h: bh });
  $('offval').textContent = s.offset == null ? '–' : `${s.offset > 0 ? '+' : ''}${s.offset.toFixed(1)} °C`;
  const ds = $('diffsel');
  if (s.differential == null) { ds.disabled = true; ds.innerHTML = `<option>${T('necunoscut')}</option>`; }
  else {
    const known = HYST.map(([c]) => c);
    const opts = known.includes(s.differential) ? HYST : [...HYST, [s.differential, T('Cod necunoscut {n}', { n: s.differential })]];
    ds.innerHTML = opts.map(([c, t]) => `<option value="${c}">${t}</option>`).join('');
    ds.value = String(s.differential); ds.disabled = false;
  }
  const chip = (t, cls) => `<span class="chip ${cls}">${t}</span>`;
  $('chips').innerHTML = [
    s.battery_ok == null ? chip(T('Baterie: necunoscută'), '') : s.battery_ok ? chip(T('Baterie OK'), 'ok') : chip(T('Baterie slabă'), 'warn'),
    s.gateway_online == null ? chip(T('Gateway: necunoscut'), '') : s.gateway_online ? chip(T('Gateway online'), 'ok') : chip(T('Gateway offline'), 'warn'),
    s.frost != null ? chip(T('Anti-îngheț {v} °C', { v: s.frost.toFixed(s.frost % 1 ? 1 : 0) }) + (s.frost_active ? T(' · în acțiune') : ''), s.frost_active ? 'warn' : 'ok') : chip(s.frost_active ? T('Anti-îngheț în acțiune') : T('Anti-îngheț: necunoscut'), s.frost_active ? 'warn' : ''),
    chip(s.rssi ? T('Semnal {v}', { v: s.rssi }) : T('Semnal: necunoscut'), ''),
  ].join('');
  if (!editing) $('spin').value = s.setpoint.toFixed(1);
  const age = Math.round(Date.now() / 1000 - s.ts);
  const rep = s.last_report ? Math.round(Date.now() / 1000 - s.last_report) : null;
  $('foot').textContent = T('Ultima interogare: {t} ({a})', { t: fmtDT(s.ts), a: age < 120 ? T('acum') : T('{d} în urmă', { d: fmtDur(age) }) }) +
    (rep !== null && rep > 1800 ? T(' · atenție: termostatul a raportat ultima dată acum {d}, valorile pot fi vechi', { d: fmtDur(rep) }) : '') +
    (s.ok === false ? T(' · eroare Salus: {e}', { e: s.error }) : '');
}
let stateRetry;
async function loadState() {
  try {
    const s = await api('/api/state');
    renderState(s);
    clearTimeout(stateRetry);
    if (!s.available) stateRetry = setTimeout(loadState, 4000);   // termostat nou: așteptăm prima citire
  } catch (e) { /* ignorat */ }
}

function clamp(v) { return Math.min(st?.max ?? 34.5, Math.max(st?.min ?? 5, Math.round(v * 10) / 10)); }
function cur() { const v = parseFloat($('spin').value.replace(',', '.')); return isNaN(v) ? (st?.setpoint ?? 20) : v; }
function bump(d) { armRevert(); $('spin').value = clamp(cur() + d).toFixed(1); }

$('spin').addEventListener('input', armRevert);
$('m1').onclick = () => bump(-0.1);
$('p1').onclick = () => bump(0.1);
document.querySelectorAll('.steps button').forEach((b) => (b.onclick = () => bump(parseFloat(b.dataset.d))));
$('diffsel').onchange = (e) => {
  const v = parseInt(e.target.value, 10);
  const lbl = e.target.selectedOptions[0].textContent;
  if (confirm(T('Setezi histerezisul la {v}? Termostatul va comuta centrala după noua valoare.', { v: lbl }))) cmd('/api/differential', { value: v }, T('Histerezis'));
  else if (st?.differential != null) e.target.value = String(st.differential);
};
$('apply').onclick = async () => {
  const v = clamp(cur());
  $('spin').value = v.toFixed(1);
  disarmRevert();
  await cmd('/api/setpoint', { value: v }, T('Setat {v} °C', { v: v.toFixed(1) }));
  if (st && Math.abs(st.setpoint - v) > 0.05) say(T('Am trimis {v}, dar termostatul raportează {r} °C (poate rotunji la 0.5).', { v: v.toFixed(1), r: st.setpoint.toFixed(1) }), 'err');
};
const CONF = T('confirmat de termostat ✓');
const NOCONF = T('trimis; termostatul nu a confirmat încă (poate dura câteva minute, verifică mai târziu)');
async function cmd(path, body, label) {
  say(T('Trimit…'));
  document.querySelectorAll('button').forEach((b) => (b.disabled = true));
  try {
    const r = await post(path, body);
    renderState(r);
    say(`${label}: ${r.confirmed === false ? NOCONF : CONF}`, r.confirmed === false ? 'err' : 'ok');
  } catch (e) { say(e.message, 'err'); loadState(); }
  document.querySelectorAll('button').forEach((b) => (b.disabled = false));
  Object.keys(charts).forEach(renderCtl);
  if (typeof renderSchedule === 'function') renderSchedule();
}
$('mode').onchange = (ev) => cmd('/api/mode', { mode: ev.target.checked ? 'winter' : 'off' }, ev.target.checked ? T('Mod iarnă') : T('Mod vară'));
document.querySelectorAll('#seg button').forEach((b) => (b.onclick = () => cmd('/api/mode', { mode: b.dataset.m }, b.textContent)));
document.querySelectorAll('#boostoff button').forEach((b) => (b.onclick = () => {
  if (confirm(T('Pornești boost {h} h? Centrala va porni imediat.', { h: b.dataset.h }))) cmd('/api/boost', { hours: +b.dataset.h }, T('Boost'));
}));
$('boostcancel').onclick = () => cmd('/api/boost/cancel', {}, T('Boost anulat'));
$('offm').onclick = () => st?.offset != null && cmd('/api/offset', { value: Math.max(-3, st.offset - 0.5) }, T('Calibrare'));
$('offp').onclick = () => st?.offset != null && cmd('/api/offset', { value: Math.min(3, st.offset + 0.5) }, T('Calibrare'));
$('wake').onclick = async () => {
  const btn = $('wake'), res = $('wakeres'), t0 = Date.now();
  const stamp = () => { const d = new Date(); return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; };
  document.querySelectorAll('button').forEach((b) => (b.disabled = true));
  res.style.color = 'var(--mut)';
  const tick = setInterval(() => { btn.textContent = T('Trezesc termostatul… {s} s', { s: Math.round((Date.now() - t0) / 1000) }); }, 500);
  btn.textContent = T('Trezesc termostatul… {s} s', { s: 0 });
  res.textContent = T('{t} – cerere trimisă, aștept raportarea termostatului (max ~25 s)…', { t: stamp() });
  try {
    const r = await post('/api/refresh', {});
    renderState(r);
    res.style.color = r.reported ? 'var(--ok)' : 'var(--warn)';
    res.textContent = r.reported
      ? T('{t} – ✓ termostatul a raportat acum ({s} s)', { t: stamp(), s: Math.round((Date.now() - t0) / 1000) })
      : T('{t} – cererea a ajuns la cloud, dar termostatul nu a raportat încă. Poate dura câteva minute; valorile se actualizează singure.', { t: stamp() });
    say(r.reported ? T('Termostatul a raportat acum ✓') : T('Cerere trimisă, termostatul nu a raportat încă.'), r.reported ? 'ok' : 'err');
  } catch (e) {
    res.style.color = 'var(--err)';
    res.textContent = T('{t} – eroare: {e}', { t: stamp(), e: e.message });
    say(e.message, 'err');
  }
  clearInterval(tick);
  btn.textContent = T('Trezește termostatul acum');
  document.querySelectorAll('button').forEach((b) => (b.disabled = false));
  Object.keys(charts).forEach(renderCtl);
  if (typeof renderSchedule === 'function') renderSchedule();
};
async function loadDiag() {
  const out = $('diagout');
  out.textContent = T('Se încarcă…');
  const ac = new AbortController(), to = setTimeout(() => ac.abort(), 15000);
  try {
    const d = await api('/api/diag', { signal: ac.signal });
    const rows = Object.entries(d.attrs);
    const w = (d.writes || []).map((x) => `${fmtDT(x.ts)}:${pad(new Date(x.ts * 1000).getSeconds())}  ${Object.entries(x.pairs).map(([k, v]) => k + '=' + v).join(' ')}`).join('\n');
    out.textContent = T('dispozitiv {d}', { d: d.device }) + '\n' + (rows.length
      ? rows.map(([k, v]) => `${k.padEnd(8)} ${String(v.value).padEnd(10)} ${v.age_s == null ? '' : T('raportat acum {d}', { d: fmtDur(v.age_s) })}`).join('\n')
      : T('Nicio valoare citită încă de la Salus.')) + '\n\n' + T('Scrieri trimise de aplicație de la pornire (F=60 = trezire):') + '\n' + (w || T('niciuna'));
  } catch (e) { out.textContent = e.name === 'AbortError' ? T('Serverul nu a răspuns în 15 s.') : T('Eroare: {e}', { e: e.message }); }
  clearTimeout(to);
}
$('diag').addEventListener('toggle', () => { if ($('diag').open) loadDiag(); });


// ------------------------------------------------------------ program orar
const DSHORT = ['Lu', 'Ma', 'Mi', 'Jo', 'Vi', 'Sâ', 'Du'].map((d) => T(d));
let sch = null, schDraft = null, schDay = (new Date().getDay() + 6) % 7;
const clone = (o) => JSON.parse(JSON.stringify(o));
const tHue = (t) => Math.round(Math.max(0, Math.min(240, 240 - ((t - 14) / 12) * 230)));
const dirtyDay = (i) => sch && schDraft && sch.days[i] && schDraft[i] && JSON.stringify(schDraft[i]) !== JSON.stringify(sch.days[i].points);

function renderStrip(pts) {
  const p = [...pts].sort((a, b) => a.time.localeCompare(b.time));
  if (!p.length) { $('strip').innerHTML = ''; return; }
  const mins = (t) => +t.slice(0, 2) * 60 + +t.slice(3);
  const segs = [];
  segs.push({ from: 0, to: mins(p[0].time), t: p[p.length - 1].temp });
  p.forEach((x, i) => segs.push({ from: mins(x.time), to: i + 1 < p.length ? mins(p[i + 1].time) : 1440, t: x.temp }));
  $('strip').innerHTML = segs.filter((g) => g.to > g.from).map((g) => `<i style="width:${(g.to - g.from) / 14.4}%;background:hsl(${tHue(g.t)} 80% 55%)" title="${pad(Math.floor(g.from / 60))}:${pad(g.from % 60)}–${pad(Math.floor(g.to / 60) % 24)}:${pad(g.to % 60)} · ${g.t.toFixed(1)} °C"></i>`).join('');
}
function renderSchedule() {
  if (!sch) return;
  const ok = sch.editable;
  $('dtabs').innerHTML = DSHORT.map((n, i) => `<button data-i="${i}" class="${i === schDay ? 'sel' : ''} ${dirtyDay(i) ? 'dirty' : ''}">${n}</button>`).join('');
  $('dtabs').querySelectorAll('button').forEach((b) => (b.onclick = () => { schDay = +b.dataset.i; renderSchedule(); }));
  const pts = (schDraft && schDraft[schDay]) || [];
  renderStrip(pts);
  $('schedinfo').textContent = ok ? '' : (sch.reason || '');
  $('schedinfo').className = 'msg' + (ok ? '' : ' err');
  $('pts').innerHTML = pts.map((p, i) => `<div class="ptrow" data-i="${i}"><span class="tsel"><select data-t="h" ${ok ? '' : 'disabled'}>${Array.from({ length: 24 }, (_, h) => `<option ${pad(h) === p.time.slice(0, 2) ? 'selected' : ''}>${pad(h)}</option>`).join('')}</select>:<select data-t="m" ${ok ? '' : 'disabled'}>${Array.from({ length: 60 }, (_, m) => `<option ${pad(m) === p.time.slice(3) ? 'selected' : ''}>${pad(m)}</option>`).join('')}</select></span>
    <button data-a="-" ${ok ? '' : 'disabled'}>−</button><span class="tv">${p.temp.toFixed(1)} °C</span><button data-a="+" ${ok ? '' : 'disabled'}>+</button>
    <button data-a="x" ${ok ? '' : 'disabled'} aria-label="${T('Șterge punctul')}">✕</button></div>`).join('') || `<div class="msg">${T('Nu există puncte pentru această zi.')}</div>`;
  $('pts').querySelectorAll('.ptrow').forEach((row) => {
    const i = +row.dataset.i, p = pts[i];
    row.querySelectorAll('select').forEach((sel) => (sel.onchange = () => {
      const h = row.querySelector('[data-t=h]').value, m = row.querySelector('[data-t=m]').value;
      if (pts.some((q, j) => j !== i && q.time === `${h}:${m}`)) { $('schedmsg').textContent = T('Există deja un punct la {t}.', { t: `${h}:${m}` }); $('schedmsg').className = 'msg err'; renderSchedule(); return; }
      p.time = `${h}:${m}`; pts.sort((a, b) => a.time.localeCompare(b.time)); renderSchedule();
    }));
    row.querySelectorAll('button').forEach((b) => (b.onclick = () => {
      if (b.dataset.a === 'x') pts.splice(i, 1);
      else p.temp = Math.min(34.5, Math.max(5, Math.round((p.temp + (b.dataset.a === '+' ? .5 : -.5)) * 2) / 2));
      renderSchedule();
    }));
  });
  ['addpt', 'schedsave'].forEach((id) => ($(id).style.display = ok ? '' : 'none'));
  document.querySelector('.copyrow').style.display = ok ? '' : 'none';
  $('addpt').disabled = pts.length >= 6;
  $('schedsave').disabled = !schDraft || ![0, 1, 2, 3, 4, 5, 6].some(dirtyDay);
  const fm = (t) => (t ? fmtDT(t) : null);
  $('restbk').disabled = !sch.backup_at; $('restorig').disabled = !sch.original_at;
  $('bkinfo').textContent = T('Ultima copie: {a} · original: {b}', { a: fm(sch.backup_at) || T('încă nu există'), b: fm(sch.original_at) || T('încă nu există') });
}
async function loadSchedule() {
  try {
    sch = await api('/api/schedule');
    schDraft = sch.days.map((d) => clone(d.points));
    if (!sch.days.length) $('schedinfo').className = 'msg err';
    renderSchedule();
    if (!sch.days.length) { $('schedinfo').textContent = sch.reason; ['addpt', 'schedsave'].forEach((id) => ($(id).style.display = 'none')); document.querySelector('.copyrow').style.display = 'none'; }
  } catch (e) { $('schedinfo').textContent = e.message; $('schedinfo').className = 'msg err'; }
}
$('addpt').onclick = () => {
  const pts = schDraft && schDraft[schDay];
  if (!pts || pts.length >= 6) return;
  const last = pts[pts.length - 1];
  const used = new Set(pts.map((p) => p.time));
  let m = last ? Math.min(23 * 60 + 30, +last.time.slice(0, 2) * 60 + +last.time.slice(3) + 60) : 6 * 60;
  while (used.has(`${pad(Math.floor(m / 60))}:${pad(m % 60)}`) && m < 24 * 60) m += 1;
  pts.push({ time: `${pad(Math.floor(m / 60) % 24)}:${pad(m % 60)}`, temp: last ? last.temp : 21 });
  pts.sort((a, b) => a.time.localeCompare(b.time));
  renderSchedule();
};
document.querySelectorAll('.copyrow button').forEach((b) => (b.onclick = () => {
  const target = { wd: [0, 1, 2, 3, 4], we: [5, 6], all: [0, 1, 2, 3, 4, 5, 6] }[b.dataset.c].filter((i) => i !== schDay);
  target.forEach((i) => (schDraft[i] = clone(schDraft[schDay])));
  renderSchedule();
  $('schedmsg').textContent = T('Copiat în {d}. Apasă „Salvează programul" ca să ajungă la termostat.', { d: target.map((i) => DSHORT[i]).join(', ') }); $('schedmsg').className = 'msg';
}));
async function schedCall(path, body, label) {
  $('schedmsg').textContent = T('Trimit către termostat… (până la ~30 s)'); $('schedmsg').className = 'msg';
  document.querySelectorAll('button').forEach((b) => (b.disabled = true));
  try {
    const r = await post(path, body);
    sch = r; schDraft = sch.days.map((d) => clone(d.points));
    const text = r.unchanged ? T('Nicio modificare de trimis.') : `${label}: ${r.confirmed === false ? NOCONF : CONF}`;
    say(text, r.confirmed === false ? 'err' : 'ok'); $('schedmsg').textContent = text; $('schedmsg').className = 'msg ' + (r.confirmed === false ? 'err' : 'ok');
  } catch (e) { $('schedmsg').textContent = e.message; $('schedmsg').className = 'msg err'; say(e.message, 'err'); }
  document.querySelectorAll('button').forEach((b) => (b.disabled = false));
  Object.keys(charts).forEach(renderCtl);
  if (typeof renderSchedule === 'function') renderSchedule();
  renderSchedule();
}
$('schedsave').onclick = () => {
  const days = {};
  [0, 1, 2, 3, 4, 5, 6].forEach((i) => { if (dirtyDay(i)) days[i] = schDraft[i]; });
  const names = Object.keys(days).map((i) => DSHORT[i]).join(', ');
  if (confirm(T('Salvezi programul pentru: {d}? Se face o copie de siguranță înainte.', { d: names }))) schedCall('/api/schedule', { days }, T('Program salvat'));
};
$('schedreload').onclick = async () => { await loadSchedule(); $('schedmsg').textContent = T('Reîncărcat de la ultima citire din cloud.'); $('schedmsg').className = 'msg'; };
$('restbk').onclick = () => { if (confirm(T('Revii la programul de dinainte de ultima salvare?'))) schedCall('/api/schedule/restore', { which: 'backup' }, T('Program restaurat')); };
$('restorig').onclick = () => { if (confirm(T('Revii la programul original (cum era la prima salvare din această aplicație)?'))) schedCall('/api/schedule/restore', { which: 'original' }, T('Program restaurat')); };

// ------------------------------------------------------------ grafice (fiecare are propriile controale)
const PRESETS = [['24h', '24 ore'], ['7d', '7 zile'], ['10d', '10 zile'], ['30d', '30 zile'], ['90d', '3 luni'], ['1y', '1 an'], ['2y', '2 ani'], ['5y', '5 ani'], ['custom', 'Personalizat']].map(([v, t]) => [v, T(t)]);
const SPAN = { '7d': 7, '10d': 10, '30d': 30, '90d': 90, '1y': 365, '2y': 730, '5y': 1826 };
const GRAN_LABEL = Object.fromEntries(Object.entries({ auto: 'Auto', '15m': '15 min', '30m': '30 min', '1h': '1 oră', '3h': '3 ore', '6h': '6 ore', '12h': '12 ore', '1d': '1 zi', '1w': '1 săptămână', '1m': '1 lună' }).map(([k, v]) => [k, T(v)]));
const GSECS = { '15m': 900, '30m': 1800, '1h': 3600, '3h': 10800, '6h': 21600, '12h': 43200 };
const charts = {
  A: { range: '24h', gran: 'auto', grans: ['auto', '15m', '1h', '6h', '1d', '1w', '1m'] },
  B: { range: '30d', gran: 'auto', grans: ['auto', '1h', '1d', '1w', '1m'] },
  C: { range: '10d', gran: 'auto', grans: ['auto', '1h', '6h', '1d', '1w'] },
  D: { range: '10d', gran: 'auto', grans: ['auto', '1d', '1w', '1m'] },
};
try {
  const saved = JSON.parse(localStorage.getItem('chartcfg') || '{}');
  for (const k of Object.keys(charts)) if (saved[k]) { const { range, gran, from, to } = saved[k]; if (PRESETS.some((p) => p[0] === range)) Object.assign(charts[k], { range, from, to }); if (charts[k].grans.includes(gran)) charts[k].gran = gran; }
} catch (e) { /* ignorat */ }
Object.values(charts).forEach((c) => (c.dayOffset = 0));
const saveCfg = () => { try { localStorage.setItem('chartcfg', JSON.stringify(Object.fromEntries(Object.entries(charts).map(([k, c]) => [k, { range: c.range, gran: c.gran, from: c.from, to: c.to }])))); } catch (e) { /* ignorat */ } };
const dateStr = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

function win(c) {
  if (c.range === 'custom') {
    if (!c.from || !c.to) return null;
    const f = new Date(c.from + 'T00:00:00'), t = new Date(c.to + 'T00:00:00');
    if (isNaN(f) || isNaN(t) || t < f) return null;
    t.setDate(t.getDate() + 1);
    return [Math.floor(f / 1000), Math.floor(t / 1000)];
  }
  if (c.range === '24h') {
    const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + c.dayOffset);
    const from = Math.floor(d.getTime() / 1000);
    return [from, from + 86400];
  }
  const to = Math.floor(Date.now() / 1000);
  return [to - SPAN[c.range] * 86400, to];
}
const loaders = {};
function renderCtl(k) {
  const c = charts[k], el = $('ctl' + k);
  const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + c.dayOffset);
  const today = dateStr(new Date());
  el.innerHTML = `<div class="tabs">${PRESETS.map(([v, t]) => `<button data-r="${v}" class="${c.range === v ? 'sel' : ''}">${t}</button>`).join('')}</div>
  <div class="ctlrow">
    <label>${T('Granularitate')} <select data-g>${c.grans.map((g) => `<option value="${g}" ${c.gran === g ? 'selected' : ''}>${GRAN_LABEL[g]}</option>`).join('')}</select></label>
    ${c.range === '24h' ? `<span class="daynav"><button data-n="-1">◀</button><span>${c.dayOffset === 0 ? T('Azi') : fmtDF(d)}</span><button data-n="1" ${c.dayOffset >= 0 ? 'disabled' : ''}>▶</button></span>` : ''}
    ${c.range === 'custom' ? `<span class="custom">${T('de la')} <input type="date" data-f max="${today}" value="${c.from || ''}"> ${T('până la')} <input type="date" data-t max="${today}" value="${c.to || ''}"></span>` : ''}
  </div>`;
  el.querySelectorAll('[data-r]').forEach((b) => (b.onclick = () => {
    c.range = b.dataset.r; c.dayOffset = 0;
    if (c.range === 'custom' && !c.from) { const t = new Date(), f = new Date(); f.setDate(f.getDate() - 30); c.from = dateStr(f); c.to = dateStr(t); }
    saveCfg(); renderCtl(k); loaders[k]();
  }));
  el.querySelector('[data-g]').onchange = (e) => { c.gran = e.target.value; saveCfg(); loaders[k](); };
  el.querySelectorAll('[data-n]').forEach((b) => (b.onclick = () => { c.dayOffset = Math.min(0, c.dayOffset + +b.dataset.n); renderCtl(k); loaders[k](); }));
  const f = el.querySelector('[data-f]'), t = el.querySelector('[data-t]');
  if (f) f.onchange = () => { c.from = f.value; saveCfg(); loaders[k](); };
  if (t) t.onchange = () => { c.to = t.value; saveCfg(); loaders[k](); };
}

const gsecs = (g) => GSECS[g] ?? (parseInt(g, 10) || 0);
const isCal = (g) => g === '1d' || g === '1w' || g === '1m';
const xTick = (span) => (v) => { const d = new Date(v * 1000); return span <= 2 * 86400 ? `${pad(d.getHours())}:${pad(d.getMinutes())}` : span <= 200 * 86400 ? `${pad(d.getDate())}.${pad(d.getMonth() + 1)}` : `${pad(d.getMonth() + 1)}.${d.getFullYear()}`; };
// etichetă completă a găleții, pentru tooltip
function fmtBucket(t, e, g) {
  const d = new Date(t * 1000);
  if (g === '1d') return fmtDF(d);
  if (g === '1w') return `${fmtD(t)} – ${fmtDF(new Date((e - 86400) * 1000))}`;
  if (g === '1m') return `${pad(d.getMonth() + 1)}.${d.getFullYear()}`;
  return gsecs(g) >= 900 ? `${fmtDT(t)}–${fmtT(e)}` : fmtDT(t);
}
const midOf = (t, e, g) => (isCal(g) || gsecs(g) >= 3600 ? (t + e) / 2 : t);
const showMsg = (k, text, cls = 'err') => { $('msg' + k).textContent = text || ''; $('msg' + k).className = 'msg ' + cls; };
const baseScales = (span, w) => ({
  x: { type: 'linear', min: w[0], max: w[1], ticks: { callback: xTick(span), maxTicksLimit: 7, color: C().mut }, grid: { color: C().grid } },
  y: { ticks: { color: C().mut }, grid: { color: C().grid }, title: { display: true, text: '°C', color: C().mut } },
  y2: { min: 0, max: 1, display: false },
});
const LBL_HEAT = T('Centrală');
const heatDs = (rows, g) => ({ label: LBL_HEAT, data: rows.map((r) => ({ x: midOf(r.t, r.end, g), y: r.heating, r })), borderWidth: 0, backgroundColor: 'rgba(232,89,12,.25)', fill: 'origin', pointRadius: 0, stepped: 'middle', yAxisID: 'y2' });
function heatLabel(c, g) {
  const r = c.raw.r, len = Math.max(1, Math.min(r.end, Date.now() / 1000) - r.t);
  if (!isCal(g) && gsecs(g) < 900) return r.heating >= .99 ? T('Centrală: pornită') : r.heating <= 0 ? T('Centrală: oprită') : T('Centrală: a funcționat {a} din {b}', { a: fmtDur(r.heat_s), b: fmtDur(len) });
  return T('Centrală: a funcționat {a} din {b} ({p}%)', { a: fmtDur(r.heat_s), b: fmtDur(len), p: Math.round(r.heating * 100) });
}
function tempTooltip(g) {
  return {
    callbacks: {
      title: (it) => { const r = it[0].raw.r; return r ? fmtBucket(r.t, r.end, g) : fmtDT(it[0].parsed.x); },
      label: (c) => c.dataset.label === LBL_HEAT ? heatLabel(c, g) : `${c.dataset.label}: ${c.parsed.y.toFixed(1)} °C`,
    },
  };
}
const put = (inst, el, type, data, options) => { if (inst) { inst.data = data; inst.options = options; inst.update(); return inst; } return new Chart(el, { type, data, options }); };

async function loadA() {
  const c = charts.A, w = win(c);
  if (!w) { showMsg('A', T('Alege data de început și de sfârșit.')); return; }
  try {
    const h = await api(`/api/history?t_from=${w[0]}&t_to=${w[1]}&gran=${c.gran}`);
    const g = h.gran, span = w[1] - w[0];
    const pts = (k) => h.rows.map((r) => ({ x: midOf(r.t, r.end, g), y: r[k], r }));
    const data = { datasets: [
      { label: T('Temperatură'), data: pts('temp'), borderColor: '#ff8a4c', backgroundColor: '#ff8a4c', pointRadius: h.rows.length < 40 ? 3 : 0, borderWidth: 2, tension: .25, yAxisID: 'y' },
      { label: T('Setată'), data: pts('setpoint'), borderColor: '#4dabf7', borderDash: [5, 4], pointRadius: 0, borderWidth: 1.5, stepped: 'middle', yAxisID: 'y' },
      heatDs(h.rows, g),
    ] };
    const opts = { responsive: true, maintainAspectRatio: false, animation: false, parsing: false, interaction: { mode: 'index', intersect: false },
      scales: baseScales(span, w), plugins: { legend: { labels: { color: C().fg, boxWidth: 12 } }, tooltip: tempTooltip(g) } };
    chT = put(chT, $('chT'), 'line', data, opts);
    const now = Date.now() / 1000;
    const on = h.rows.reduce((a, r) => a + r.heat_s, 0), tot = h.rows.reduce((a, r) => a + Math.max(1, Math.min(r.end, w[1], now) - Math.max(r.t, w[0])), 0);
    $('sumA').textContent = h.rows.length ? T('Granularitate: {g} · centrala a funcționat {a} din {b} ({p}%)', { g: GRAN_LABEL[g] || fmtDur(gsecs(g)), a: fmtDur(on), b: fmtDur(tot), p: Math.round(on / tot * 100) }) : T('Nicio citire în interval.');
    showMsg('A', '');
  } catch (e) { showMsg('A', e.message); }
  loadCycles(w);
}
async function loadCycles(w) {
  if (!w) return;
  try {
    const to = w[1], from = Math.max(w[0], to - 30 * 86400);
    const cy = await api(`/api/cycles?t_from=${from}&t_to=${to}&limit=60`);
    $('cyc').innerHTML = cy.cycles.map((c) => `<tr><td>${fmtDT(c.start)}</td><td>${c.running ? `<b style="color:var(--hot2)">${T('în curs')}</b>` : fmtDT(c.end)}</td><td>${fmtDur(c.seconds)}</td></tr>`).join('') || `<tr><td colspan="3" style="color:var(--mut)">${T('Nicio pornire în interval')}</td></tr>`;
  } catch (e) { /* ignorat */ }
}
const rowLabel = (r, g, span) => { const d = new Date(r.t * 1000); return g === '1m' ? `${pad(d.getMonth() + 1)}.${d.getFullYear()}` : isCal(g) ? fmtD(r.t) : span <= 2 * 86400 ? fmtT(r.t) : fmtDT(r.t); };

async function loadB() {
  const c = charts.B, w = win(c);
  if (!w) { showMsg('B', T('Alege data de început și de sfârșit.')); return; }
  try {
    const rt = await api(`/api/runtime?t_from=${w[0]}&t_to=${w[1]}&gran=${c.gran}`);
    const g = rt.gran, span = w[1] - w[0];
    const mins = g === '1h' || Math.max(0, ...rt.rows.map((r) => r.seconds)) <= 3600;
    const rdata = { labels: rt.rows.map((r) => rowLabel(r, g, span)), datasets: [{ label: T('Funcționare'), data: rt.rows.map((r) => mins ? r.seconds / 60 : r.seconds / 3600), backgroundColor: '#e8590c', borderRadius: 4, maxBarThickness: 40 }] };
    const ropts = { responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: 'index', intersect: false },
      scales: { x: { ticks: { color: C().mut, maxTicksLimit: 8 }, grid: { display: false } }, y: { beginAtZero: true, ticks: { color: C().mut }, grid: { color: C().grid }, title: { display: true, text: mins ? T('minute') : T('ore'), color: C().mut } } },
      plugins: { legend: { display: false }, tooltip: { callbacks: {
        title: (it) => { const r = rt.rows[it[0].dataIndex]; return fmtBucket(r.t, r.end, g); },
        label: (it) => { const r = rt.rows[it.dataIndex]; return T(r.cycles === 1 ? 'A funcționat {a} din {b} ({p}%) · {n} pornire' : 'A funcționat {a} din {b} ({p}%) · {n} porniri', { a: fmtDur(r.seconds), b: fmtDur(r.span), p: Math.round(r.seconds / r.span * 100), n: r.cycles }); } } } } };
    chR = put(chR, $('chR'), 'bar', rdata, ropts);
    const tot = rt.rows.reduce((a, r) => a + r.seconds, 0), n = rt.rows.reduce((a, r) => a + r.cycles, 0);
    $('sumB').textContent = T('Granularitate: {g} · total {t} · {n} porniri', { g: GRAN_LABEL[g] || fmtDur(gsecs(g)), t: fmtDur(tot), n });
    showMsg('B', '');
  } catch (e) { showMsg('B', e.message); }
}

async function outdoorFor(w, g) {
  try { return (await api(`/api/outdoor?t_from=${w[0]}&t_to=${w[1]}&gran=${g}`)).rows; } catch (e) { throw new Error(T('Exterior indisponibil: {e}', { e: e.message })); }
}
async function loadC() {
  const c = charts.C, w = win(c);
  if (!w) { showMsg('C', T('Alege data de început și de sfârșit.')); return; }
  try {
    const h = await api(`/api/history?t_from=${w[0]}&t_to=${w[1]}&gran=${c.gran}`);
    const g = h.gran, span = w[1] - w[0];
    const mid = Object.fromEntries(h.rows.map((r) => [r.t, midOf(r.t, r.end, g)]));
    let out = [], err = '';
    try { out = (await outdoorFor(w, g)).map((p) => ({ x: mid[p.t] ?? p.t, y: p.temp })); } catch (e) { err = e.message; }
    const data = { datasets: [
      { label: T('Interior'), data: h.rows.map((r) => ({ x: midOf(r.t, r.end, g), y: r.temp, r })), borderColor: '#ff8a4c', backgroundColor: '#ff8a4c', pointRadius: h.rows.length < 40 ? 3 : 0, borderWidth: 2, tension: .25, yAxisID: 'y' },
      { label: T('Exterior'), data: out, borderColor: '#4dabf7', backgroundColor: '#4dabf7', pointRadius: out.length < 40 ? 3 : 0, borderWidth: 2, tension: .25, yAxisID: 'y' },
      heatDs(h.rows, g),
    ] };
    const opts = { responsive: true, maintainAspectRatio: false, animation: false, parsing: false, interaction: { mode: 'index', intersect: false },
      scales: baseScales(span, w), plugins: { legend: { labels: { color: C().fg, boxWidth: 12 } }, tooltip: tempTooltip(g) } };
    chC = put(chC, $('chC'), 'line', data, opts);
    showMsg('C', err);
  } catch (e) { showMsg('C', e.message); }
}
async function loadD() {
  const c = charts.D, w = win(c);
  if (!w) { showMsg('D', T('Alege data de început și de sfârșit.')); return; }
  try {
    const rt = await api(`/api/runtime?t_from=${w[0]}&t_to=${w[1]}&gran=${c.gran}&min_day=true`);
    const g = rt.gran, span = w[1] - w[0];
    let out = {}, err = '';
    try { for (const p of await outdoorFor(w, g)) out[p.t] = p.temp; } catch (e) { err = e.message; }
    const d2 = { labels: rt.rows.map((r) => rowLabel(r, g, span)), datasets: [
      { type: 'line', label: T('Exterior (medie)'), order: 0, data: rt.rows.map((r) => out[r.t] ?? null), borderColor: '#4dabf7', backgroundColor: '#4dabf7', pointRadius: rt.rows.length < 60 ? 3 : 0, borderWidth: 2.5, tension: .25, spanGaps: true, yAxisID: 'y2' },
      { type: 'bar', label: T('Funcționare centrală'), order: 1, data: rt.rows.map((r) => r.seconds / 3600), backgroundColor: 'rgba(232,89,12,.5)', borderColor: '#e8590c', borderWidth: 1, borderRadius: 4, maxBarThickness: 36, yAxisID: 'y' },
    ] };
    const o2 = { responsive: true, maintainAspectRatio: false, animation: false, interaction: { mode: 'index', intersect: false },
      scales: {
        x: { ticks: { color: C().mut, maxTicksLimit: 8 }, grid: { display: false } },
        y: { beginAtZero: true, suggestedMax: g === '1d' ? 4 : undefined, ticks: { color: C().mut }, grid: { color: C().grid }, title: { display: true, text: T('ore funcționare'), color: C().mut } },
        y2: { position: 'right', ticks: { color: '#4dabf7' }, grid: { display: false }, title: { display: true, text: T('°C exterior'), color: '#4dabf7' } },
      },
      plugins: { legend: { labels: { color: C().fg, boxWidth: 12 } }, tooltip: { callbacks: {
        title: (it) => { const r = rt.rows[it[0].dataIndex]; return fmtBucket(r.t, r.end, g); },
        label: (it) => it.dataset.type === 'line' ? T('Exterior (medie): {v} °C', { v: it.parsed.y.toFixed(1) }) : T('Centrală: {d}', { d: fmtDur(rt.rows[it.dataIndex].seconds) }) } } } };
    chD = put(chD, $('chD'), 'bar', d2, o2);
    showMsg('D', err);
  } catch (e) { showMsg('D', e.message); }
}
Object.assign(loaders, { A: loadA, B: loadB, C: loadC, D: loadD });
const loadCharts = () => Promise.all([loadA(), loadB()]);
const loadCompare = () => Promise.all([loadC(), loadD()]);
const loadAll = () => Promise.all([loadCharts(), loadCompare()]);
let chT, chR, chC, chD;
Object.keys(charts).forEach(renderCtl);

// ------------------------------------------------------------ meteo
function wmo(c) {
  if (c == null) return ['·', ''];
  if (c === 0) return ['☀️', T('Senin')];
  if (c === 1) return ['🌤️', T('Mai mult senin')];
  if (c === 2) return ['⛅', T('Parțial noros')];
  if (c === 3) return ['☁️', T('Noros')];
  if (c === 45 || c === 48) return ['🌫️', T('Ceață')];
  if (c >= 51 && c <= 55) return ['🌦️', T('Burniță')];
  if (c === 56 || c === 57) return ['🌧️', T('Burniță înghețată')];
  if (c === 61) return ['🌧️', T('Ploaie slabă')];
  if (c === 63) return ['🌧️', T('Ploaie')];
  if (c === 65) return ['🌧️', T('Ploaie puternică')];
  if (c === 66 || c === 67) return ['🌧️', T('Polei')];
  if (c === 71) return ['🌨️', T('Ninsoare slabă')];
  if (c === 73) return ['🌨️', T('Ninsoare')];
  if (c === 75 || c === 77) return ['❄️', T('Ninsoare puternică')];
  if (c >= 80 && c <= 82) return ['🌦️', T('Averse')];
  if (c === 85 || c === 86) return ['🌨️', T('Averse de zăpadă')];
  if (c >= 95) return ['⛈️', T('Furtună')];
  return ['·', ''];
}
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
let weather = null, locTimer;
const r1 = (v) => (v == null ? '–' : Math.round(v));

async function loadWeather(refresh = false) {
  try {
    weather = await api('/api/weather' + (refresh ? '?refresh=true' : ''));
    const L = weather.location;
    $('locname').textContent = [L.name, L.admin1, L.country].filter(Boolean).join(', ') + (L.default ? T(' (implicit – alege-ți locația)') : '');
    const c = weather.current;
    $('otemp').textContent = c.temp == null ? '--' : c.temp.toFixed(1);
    const [ic, txt] = wmo(c.code);
    $('odesc').innerHTML = `${ic} ${txt}<br>${c.feels != null ? T('Resimțit {v} °C · ', { v: r1(c.feels) }) : ''}${c.humidity != null ? T('{h}% umiditate', { h: c.humidity }) : ''}<br>${c.wind != null ? T('Vânt {v} km/h', { v: r1(c.wind) }) : ''}`;
    const fut = weather.daily.filter((d) => !d.past);
    $('days').innerHTML = fut.map((d, i) => {
      const dt = new Date(d.date + 'T12:00:00');
      const name = i === 0 ? T('Azi') : dt.toLocaleDateString(LOC, { weekday: 'short' }) + ' ' + dt.getDate();
      const rain = d.precip != null && d.precip >= 0.1 ? `${d.precip.toFixed(1)} mm${d.pprob != null ? ' · ' + d.pprob + '%' : ''}` : '';
      return `<div class="day${i === 0 ? ' today' : ''}" title="${esc(wmo(d.code)[1])}"><div>${name}</div><div class="ic">${wmo(d.code)[0]}</div><div class="hi">${r1(d.tmax)}°</div><div class="lo">${r1(d.tmin)}°</div><div class="rn">${rain}</div></div>`;
    }).join('');
    $('wmsg').textContent = weather.stale ? T('Date mai vechi: Open-Meteo nu a răspuns la ultima reîmprospătare.') : '';
    $('wmsg').className = 'msg err';
    loadCompare();
  } catch (e) { $('wmsg').textContent = e.message; $('wmsg').className = 'msg err'; }
}

$('locbtn').onclick = () => { const s = $('locsearch'); s.style.display = s.style.display === 'none' ? 'block' : 'none'; if (s.style.display === 'block') $('locq').focus(); };
async function searchPlaces() {
  clearTimeout(locTimer);
  const q = $('locq').value.trim(), stat = $('locstat');
  if (q.length < 2) { $('locres').innerHTML = ''; stat.textContent = ''; return; }
  stat.textContent = T('Caut…'); stat.className = 'msg';
  try {
    const r = await api('/api/places?q=' + encodeURIComponent(q));
    stat.textContent = r.results.length ? '' : T('Niciun rezultat pentru „{q}”.', { q });
    $('locres').innerHTML = r.results.map((p, i) => `<button type="button" data-i="${i}">${esc([p.name, p.admin1, p.country].filter(Boolean).join(', '))}</button>`).join('');
    $('locres').querySelectorAll('button').forEach((b) => (b.onclick = async () => {
      const p = r.results[+b.dataset.i];
      stat.textContent = T('Salvez locația…'); stat.className = 'msg';
      try {
        await post('/api/location', p);
        $('locsearch').style.display = 'none'; $('locq').value = ''; $('locres').innerHTML = ''; stat.textContent = '';
        $('wmsg').textContent = T('Încarc meteo pentru {n}…', { n: p.name }); $('wmsg').className = 'msg';
        loadWeather(true);
      } catch (e) { stat.textContent = T('Nu am putut salva: {e}', { e: e.message }); stat.className = 'msg err'; }
    }));
  } catch (e) { stat.textContent = T('Căutarea a eșuat: {e}', { e: e.message }); stat.className = 'msg err'; $('locres').innerHTML = ''; }
}
$('locq').addEventListener('input', () => { clearTimeout(locTimer); locTimer = setTimeout(searchPlaces, 350); });
$('locq').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); searchPlaces(); } });

// ---------------------------------------------------------------- cont, termostate, administrare
let ME = null, ADMIN_USERS = [];
const aMsg = (t, cls = '') => { const m = $('acctmsg'); if (m) { m.textContent = t; m.className = 'msg ' + cls; } };
const aErr = (e) => aMsg(e.message, 'err');

async function loadMe() {
  ME = await api('/api/me');
  if (ME.is_admin) { try { ADMIN_USERS = (await api('/api/admin/users')).users; } catch (e) { ADMIN_USERS = []; } }
  const ids = ME.thermostats.map((t) => String(t.id));
  if (ids.length && !ids.includes(String(TH))) { TH = ids[0]; try { localStorage.setItem('th', TH); } catch (e) { /* ignorat */ } }
  document.body.classList.toggle('nothermo', !ids.length);
  const sel = $('thsel');
  sel.hidden = ids.length < 2;
  sel.innerHTML = ME.thermostats.map((t) => `<option value="${t.id}">${esc(t.name)}</option>`).join('');
  if (ids.length) sel.value = String(TH);
  { const cur = ME.thermostats.find((t) => String(t.id) === String(TH)); if (cur && !(st && st.thermostat)) showTh({ name: cur.name }); }
  $('acctname').textContent = ME.email.split('@')[0];
  $('acctbtn').title = ME.email;
  renderAcct();
  return ME;
}
$('thsel').onchange = (e) => { try { localStorage.setItem('th', e.target.value); } catch (x) { /* ignorat */ } location.reload(); };

function renderAcct() {
  const me = ME;
  const ths = me.thermostats.map((t) => `<div class="row2"><span style="flex:1 1 140px"><b>${esc(t.name)}</b> <small style="color:var(--mut)">${esc(t.account)}${t.ok === false ? ' · ⚠' : ''}</small></span>
    <button data-act="ren" data-id="${t.id}" aria-label="${T('Redenumește')}">✎</button><button data-act="del" data-id="${t.id}" aria-label="${T('Șterge')}">🗑</button></div>`).join('')
    || `<div class="msg">${T('Nu ai niciun termostat. Adaugă unul mai jos, cu contul tău Salus.')}</div>`;
  const targets = me.is_admin ? `<label class="row2">${T('Pentru utilizatorul')} <select id="addfor">${ADMIN_USERS.map((u) => `<option value="${u.id}" ${u.id === me.id ? 'selected' : ''}>${esc(u.email)}</option>`).join('')}</select></label>` : '';
  const accs = me.accounts.map((a) => `<option value="${a.id}">${esc(a.email)}</option>`).join('');
  let admin = '';
  if (me.is_admin) {
    admin = `<div class="subh">${T('Utilizatori')}</div>` + ADMIN_USERS.map((u) => `<div class="urow"><b>${esc(u.email)}</b>${u.is_admin ? `<span class="tag">${T('admin')}</span>` : ''}
      <div style="color:var(--mut);font-size:.8rem">${u.thermostats.length ? u.thermostats.map((t) => esc(t.name)).join(', ') : T('fără termostate')}</div>
      <div class="row2"><input type="password" data-pwfor="${u.id}" placeholder="${T('Parolă nouă')}" autocomplete="new-password"><button data-act="reset" data-id="${u.id}">${T('Resetează parola')}</button>
      ${u.id !== me.id ? `<button data-act="flag" data-id="${u.id}" data-admin="${u.is_admin ? 0 : 1}">${u.is_admin ? T('Scoate admin') : T('Fă admin')}</button><button data-act="udel" data-id="${u.id}">${T('Șterge utilizatorul')}</button>` : ''}</div></div>`).join('')
      + `<div class="subh">${T('Utilizator nou')}</div><div class="row2"><input id="nuemail" placeholder="${T('Email / nume de utilizator')}" autocomplete="off"><input id="nupass" type="password" placeholder="${T('Parolă (min. 8 caractere)')}" autocomplete="new-password"></div>
      <div class="row2"><label><input type="checkbox" id="nuadmin"> ${T('administrator')}</label><button id="nubtn" class="primary">${T('Creează utilizator')}</button></div>`;
  }
  $('acctbody').innerHTML = `<div class="msg" id="acctmsg"></div>
    <div>${T('Autentificat ca')} <b>${esc(me.email)}</b>${me.is_admin ? `<span class="tag">${T('admin')}</span>` : ''}</div>
    <div class="subh">${T('Termostatele mele')}</div>${ths}
    <div class="subh">${T('Adaugă termostat')}</div>${targets}
    <div class="row2"><select id="addacc">${accs}<option value="">${T('Cont Salus nou')}</option></select></div>
    <div class="row2" id="newacc"><input id="addemail" type="email" placeholder="${T('Email cont Salus')}" autocomplete="off"><input id="addpass" type="password" placeholder="${T('Parola contului Salus')}" autocomplete="new-password"></div>
    <div class="row2"><button id="discbtn">${T('Caută dispozitive')}</button></div><div id="devlist"></div>
    <div class="subh">${T('Schimbă parola mea')}</div>
    <div class="row2"><input id="pwcur" type="password" placeholder="${T('Parola curentă')}" autocomplete="current-password"><input id="pwnew" type="password" placeholder="${T('Parola nouă (min. 8 caractere)')}" autocomplete="new-password"><button id="pwbtn">${T('Schimbă')}</button></div>
    ${admin}`;
  syncAcctForm();
}

function syncAcctForm() {
  const forOther = $('addfor') && +$('addfor').value !== ME.id;
  const acc = $('addacc');
  if (forOther) { acc.value = ''; acc.disabled = true; } else acc.disabled = false;
  $('newacc').style.display = acc.value ? 'none' : 'flex';
  $('devlist').innerHTML = '';
}

async function discover() {
  aMsg(T('Mă conectez la Salus…'));
  const body = { user_id: $('addfor') ? +$('addfor').value : null };
  if ($('addacc').value) body.account_id = +$('addacc').value; else { body.email = $('addemail').value.trim(); body.password = $('addpass').value; }
  try {
    const r = await post('/api/salus/discover', body);
    const th = r.devices.filter((d) => d.thermostat);
    aMsg(th.length ? '' : T('Nu am găsit niciun termostat în acest cont.'), th.length ? '' : 'err');
    $('devlist').innerHTML = th.map((d) => `<div class="row2"><label style="flex:0 0 auto"><input type="checkbox" data-dev="${esc(d.dev_id)}" ${d.added ? 'disabled' : 'checked'}></label>
      <input data-devname="${esc(d.dev_id)}" value="${esc(d.name)}" maxlength="60" ${d.added ? 'disabled' : ''}>${d.added ? `<small style="color:var(--mut)">${T('deja adăugat')}</small>` : ''}</div>`).join('')
      + (th.some((d) => !d.added) ? `<div class="row2"><button id="addbtn" class="primary">${T('Adaugă selectate')}</button></div>` : '');
    $('addbtn') && ($('addbtn').onclick = () => addSelected(body));
  } catch (e) { aErr(e); }
}

async function addSelected(base) {
  const devices = [...document.querySelectorAll('[data-dev]:checked')].map((c) => ({ dev_id: c.dataset.dev, name: document.querySelector(`[data-devname="${CSS.escape(c.dataset.dev)}"]`).value }));
  if (!devices.length) { aMsg(T('Alege cel puțin un dispozitiv'), 'err'); return; }
  const had = ME.thermostats.length;
  try {
    await post('/api/thermostats', { ...base, devices });
    $('addpass') && ($('addpass').value = '');
    await loadMe();
    if (!had) location.reload(); else aMsg(T('Termostat adăugat. Primele date apar în câteva secunde.'), 'ok');
  } catch (e) { aErr(e); }
}

$('acctbody').addEventListener('change', (e) => { if (e.target.id === 'addacc' || e.target.id === 'addfor') syncAcctForm(); });
$('acctbody').addEventListener('click', async (e) => {
  const b = e.target.closest('button'); if (!b) return;
  const id = +b.dataset.id;
  try {
    if (b.id === 'discbtn') await discover();
    else if (b.id === 'pwbtn') {
      await post('/api/me/password', { current: $('pwcur').value, new: $('pwnew').value });
      $('pwcur').value = ''; $('pwnew').value = ''; aMsg(T('Parola a fost schimbată.'), 'ok');
    } else if (b.id === 'nubtn') {
      await post('/api/admin/users', { email: $('nuemail').value, password: $('nupass').value, is_admin: $('nuadmin').checked });
      await loadMe(); aMsg(T('Utilizator creat.'), 'ok');
    } else if (b.dataset.act === 'ren') {
      const cur = ME.thermostats.find((t) => t.id === id);
      const n = prompt(T('Nume nou pentru termostat:'), cur ? cur.name : '');
      if (n && n.trim()) { await post('/api/thermostats/' + id, { name: n }, 'PATCH'); await loadMe(); loadState(); }
    } else if (b.dataset.act === 'del') {
      const cur = ME.thermostats.find((t) => t.id === id);
      if (confirm(T('Ștergi termostatul „{n}” și tot istoricul lui? Nu se poate anula.', { n: cur ? cur.name : '' }))) {
        await api('/api/thermostats/' + id, { method: 'DELETE' });
        if (String(TH) === String(id)) { TH = null; try { localStorage.removeItem('th'); } catch (x) { /* ignorat */ } location.reload(); return; }
        await loadMe();
      }
    } else if (b.dataset.act === 'reset') {
      const inp = document.querySelector(`[data-pwfor="${id}"]`);
      await post(`/api/admin/users/${id}/password`, { password: inp.value }); inp.value = ''; aMsg(T('Parola a fost resetată. Utilizatorul va trebui să se autentifice din nou.'), 'ok');
    } else if (b.dataset.act === 'flag') {
      await post('/api/admin/users/' + id, { is_admin: b.dataset.admin === '1' }, 'PATCH'); await loadMe();
    } else if (b.dataset.act === 'udel') {
      const u = ADMIN_USERS.find((x) => x.id === id);
      if (confirm(T('Ștergi utilizatorul {u}, cu termostatele și tot istoricul lor? Nu se poate anula.', { u: u ? u.email : '' }))) { await api('/api/admin/users/' + id, { method: 'DELETE' }); await loadMe(); }
    }
  } catch (err) { aErr(err); }
});

// ---------------------------------------------------------------- Telegram: legare, alerte, presetări
let TGI = null, TGP = [];
const tgMsg = (t, cls = '') => { const m = $('tgmsg'); if (m) { m.textContent = t; m.className = 'msg ' + cls; } };
const TG_ALERTS = [
  ['cold', 'Frig: temperatura din cameră sub', '°C', 0.5],
  ['hot', 'Cald: temperatura din cameră peste', '°C', 0.5],
  ['offline', 'Termostat fără date de peste', 'min', 1],
  ['battery', 'Baterie slabă la termostat', '', 0],
  ['heating_long', 'Centrala cere căldură continuu mai mult de', T('ore'), 0.5],
  ['gas', 'Memento pentru indexul de gaz după', T('zile'), 1],
];

async function loadTg() {
  try {
    TGI = await api('/api/telegram');
    TGP = ME && ME.thermostats.length ? (await api('/api/presets')).presets : [];
  } catch (e) { $('tgbody').innerHTML = `<div class="msg err">${esc(e.message)}</div>`; return; }
  renderTg();
}

function renderTg() {
  const i = TGI, cur = ME && ME.thermostats.find((x) => String(x.id) === String(TH));
  const bot = i.bot ? `<a href="https://t.me/${esc(i.bot)}" target="_blank" rel="noopener">@${esc(i.bot)}</a>` : '';
  const link = !i.enabled
    ? `<div class="msg">${T('Botul Telegram nu este configurat. Administratorul trebuie să pună tokenul botului (vezi README).')}</div>`
    : `<div>${T('Bot')}: ${bot || '…'}</div>
       <div class="row2"><button id="tgcode">${T('Generează cod de legare')}</button></div><div id="tgcodeout"></div>`
      + (i.chats.length ? `<div class="subh">${T('Conversații legate')}</div>` + i.chats.map((c) => `<div class="row2"><span style="flex:1 1 140px"><b>${esc(c.name || String(c.chat_id))}</b>${c.th ? ` <small style="color:var(--mut)">${esc(c.th)}</small>` : ''}</span>
          <button data-tg="unlink" data-id="${c.chat_id}">${T('Deconectează')}</button></div>`).join('') + `<div class="row2"><button id="tgtest">${T('Trimite mesaj de test')}</button></div>` : '');
  const rows = TG_ALERTS.map(([k, label, unit, step]) => {
    const a = i.alerts[k], lim = i.limits[k];
    return `<div class="row2"><label style="flex:1 1 220px"><input type="checkbox" data-al="${k}" ${a.on ? 'checked' : ''}> ${T(label)}</label>
      ${lim ? `<input type="number" data-alv="${k}" value="${a.value}" min="${lim.min}" max="${lim.max}" step="${step}" inputmode="decimal" style="flex:0 0 84px"> <small style="color:var(--mut)">${unit}</small>` : ''}</div>`;
  }).join('');
  const pr = TGP.map((p, n) => `<div class="row2"><input data-pn="${n}" value="${esc(p.name)}" maxlength="14" placeholder="${T('Nume')}" style="flex:1 1 100px">
      <input data-pt="${n}" type="number" value="${p.temp}" min="5" max="34.5" step="0.1" inputmode="decimal" style="flex:0 0 84px"> <small style="color:var(--mut)">°C</small>
      <button data-tg="prdel" data-id="${n}" aria-label="${T('Șterge')}">🗑</button></div>`).join('');
  $('tgbody').innerHTML = `<div class="msg" id="tgmsg"></div>${link}
    <div class="subh">${T('Alerte pe Telegram')}</div>
    <div style="color:var(--mut);font-size:.8rem">${T('Setările de alerte sunt personale: fiecare utilizator și le alege pentru termostatele lui.')}</div>${rows}
    <div class="row2"><button id="tgalsave" class="primary">${T('Salvează alertele')}</button></div>
    ${cur ? `<div class="subh">${T('Presetări rapide pentru')} „${esc(cur.name)}”</div>
    <div style="color:var(--mut);font-size:.8rem">${T('Apar ca butoane în bot (maxim 6).')}</div>${pr}
    <div class="row2">${TGP.length < 6 ? `<button data-tg="pradd">${T('+ Adaugă presetare')}</button>` : ''}<button id="tgprsave" class="primary">${T('Salvează presetările')}</button></div>` : ''}`;
}

function tgReadPresets() {
  return [...document.querySelectorAll('[data-pn]')].map((el) => ({ name: el.value, temp: +document.querySelector(`[data-pt="${el.dataset.pn}"]`).value }));
}

$('tg').addEventListener('toggle', () => { if ($('tg').open) loadTg(); });
$('tgbody').addEventListener('click', async (e) => {
  const b = e.target.closest('button'); if (!b) return;
  try {
    if (b.id === 'tgcode') {
      const r = await post('/api/telegram/code', {});
      $('tgcodeout').innerHTML = `<div class="msg ok">${T('Trimite botului acest mesaj (valabil {m} minute):', { m: Math.round(r.ttl / 60) })}<br><b style="font-size:1.1rem;user-select:all">/${LANG === 'en' ? 'link' : 'leaga'} ${esc(r.code)}</b></div>`;
    } else if (b.id === 'tgtest') { await post('/api/telegram/test', {}); tgMsg(T('Mesaj de test trimis.'), 'ok'); }
    else if (b.dataset.tg === 'unlink') { TGI = await api('/api/telegram/chats/' + b.dataset.id, { method: 'DELETE' }); renderTg(); tgMsg(T('Conversația a fost deconectată.'), 'ok'); }
    else if (b.id === 'tgalsave') {
      const alerts = {};
      TG_ALERTS.forEach(([k]) => { const c = document.querySelector(`[data-al="${k}"]`), v = document.querySelector(`[data-alv="${k}"]`); alerts[k] = { on: c.checked, ...(v && v.value !== '' ? { value: +v.value } : {}) }; });
      TGI = await post('/api/telegram/alerts', { alerts }); renderTg(); tgMsg(T('Alertele au fost salvate.'), 'ok');
    } else if (b.dataset.tg === 'pradd') { TGP = tgReadPresets(); TGP.push({ name: '', temp: 21 }); renderTg(); }
    else if (b.dataset.tg === 'prdel') { TGP = tgReadPresets(); TGP.splice(+b.dataset.id, 1); renderTg(); }
    else if (b.id === 'tgprsave') { TGP = (await post('/api/presets', { presets: tgReadPresets() })).presets; renderTg(); tgMsg(T('Presetările au fost salvate.'), 'ok'); }
  } catch (err) { tgMsg(err.message, 'err'); }
});

$('acctbtn').onclick = () => { $('acct').open = true; $('acctcard').scrollIntoView({ behavior: 'smooth', block: 'start' }); };
const toTop = $('totop');
function updTop() { toTop.hidden = window.scrollY < (($('now').offsetHeight || 300) + 80); }
window.addEventListener('scroll', updTop, { passive: true }); updTop();
toTop.onclick = () => window.scrollTo({ top: 0, behavior: 'smooth' });

// ---------------------------------------------------------------- consum gaz (index introdus manual)
let gasChart = null, gasTChart = null, GAS = null, BILLCFG = null, BILLP = null;
const UM = LANG === 'en' ? 'm³' : 'mc';
const nf = (v, d = 2) => Number(v).toLocaleString(LOC, { minimumFractionDigits: 0, maximumFractionDigits: d });
const isoLocal = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const fmtIso = (iso) => { const [y, m, d] = iso.split('-'); return `${d}.${m}.${y}`; };
const gmsg = (t, cls = '') => { for (const id of ['gmsg', 'gmsg2']) { const m = $(id); if (m) { m.textContent = t; m.className = 'msg ' + cls; } } };

const gnum = (id) => { const x = parseFloat($(id).value); return Number.isNaN(x) ? null : x; };
function gasFormKeep() { // păstrează ce e scris în câmpuri la re-randare (nesalvat încă)
  if (!$('gprice')) return;
  GAS.cfg = { ...GAS.cfg, price: gnum('gprice'), kwh: gnum('gkwh'), hdd_base: gnum('gbase') ?? GAS.cfg.hdd_base };
  const day = parseInt($('bday').value, 10);
  BILLCFG = { ...BILLCFG, vat: gnum('bvat') ?? 0, bill_day: Number.isNaN(day) ? null : day, tariffs: tariffsRead() };
}
async function gasSaveAll() { // un singur salvat pentru consum + factură, ca să nu se piardă nimic la re-randare
  const day = parseInt($('bday').value, 10);
  const gcfg = { price: gnum('gprice'), kwh: gnum('gkwh'), hdd_base: gnum('gbase') };
  const bcfg = { vat: gnum('bvat') ?? 0, bill_day: Number.isNaN(day) ? null : day, tariffs: tariffsRead().map((t) => ({ ...t, cap: t.cap === '' ? null : +t.cap })) };
  GAS = await post('/api/gas/config', gcfg);
  BILLCFG = await post('/api/gas/bill-config', bcfg);
  BILLP = null; renderGas(); $('gascard').querySelector('details').open = true; gmsg(T('Setări salvate.'), 'ok');
}
async function loadGas() {
  try { GAS = await api('/api/gas'); BILLCFG = await api('/api/gas/bill-config'); renderGas(); } catch (e) { $('gasbody').innerHTML = `<div class="msg err">${esc(e.message)}</div>`; }
}

function renderGas() {
  const g = GAS, c = g.cfg;
  const tile = (v, label) => `<div class="gstat"><b>${v}</b><span>${label}</span></div>`;
  let st = '';
  if (g.covered_days) {
    st += tile(`${nf(g.total_m3, 1)} ${UM}`, T('ultimele {n} zile ({c} zile cu date)', { n: g.days, c: g.covered_days }));
    st += tile(`${nf(g.avg_m3_day, 2)} ${UM}`, T('medie pe zi'));
    if (g.cost != null) st += tile(`${nf(g.cost, 0)} lei`, T('cost estimat, {n} zile', { n: g.days }));
    if (g.kwh != null) st += tile(`${nf(g.kwh, 0)} kWh`, T('energie, {n} zile', { n: g.days }));
    if (g.m3_per_hdd != null) st += tile(`${nf(g.m3_per_hdd, 3)}`, T('mc pe grad-zi ({h} grade-zi)', { h: nf(g.hdd, 0) }));
  }
  const parts = [];
  if (g.split) parts.push(T('Estimare: ~{h} mc încălzire și ~{a} mc apă caldă și gătit (≈{p} mc/zi), calculat din {n} intervale între citiri și orele în care termostatul a cerut căldură.', { h: nf(g.split.heat_m3, 1), a: nf(g.split.hot_m3, 1), p: nf(g.split.hot_per_day, 2), n: g.split.intervals }));
  else if (g.covered_days) parts.push(T('Împărțirea între încălzire și apă caldă apare după cel puțin 3 intervale între citiri (cel puțin 14 zile) cu termostatul conectat.'));
  if (g.month) parts.push(T('Luna aceasta: {s} mc până acum, estimare la final de lună ~{m} mc{c}.', { s: nf(g.month.so_far_m3, 1), m: nf(g.month.month_m3, 0), c: g.month.month_cost != null ? ` (~${nf(g.month.month_cost, 0)} lei)` : '' }));
  if (g.last_date) parts.push(T('Datele merg până la {d}. Zilele de după ultima citire apar când treci următorul index.', { d: fmtIso(g.last_date) }));
  const sc = g.scatter;
  let scNote = T('Graficul apare după a doua citire, când sunt date meteo pentru zilele respective.');
  if (sc && sc.points.length) {
    scNote = T('Fiecare punct e un interval între două citiri: consumul mediu pe zi față de temperatura medie de afară în acele zile.');
    if (sc.fit) {
      const at = (t) => nf(sc.fit.c0 + sc.fit.k * Math.max(0, sc.fit.base - t), 2);
      scNote += ' ' + T('Peste {b} °C consumi ≈{c} {u}/zi (apă caldă și gătit); fiecare grad mai rece adaugă ≈{k} {u}/zi. La 0 °C afară ≈{z} {u}/zi, la 10 °C ≈{y} {u}/zi.', { b: nf(sc.fit.base, 0), c: nf(sc.fit.c0, 2), k: nf(sc.fit.k, 2), z: at(0), y: at(10), u: UM });
    } else scNote += ' ' + T('Dreapta de tendință apare după cel puțin 3 intervale cu temperaturi diferite.');
  }
  const rows = g.readings.slice(0, 12).map((r) => `<tr><td>${fmtIso(r.d)}</td><td>${nf(r.idx, 3)}</td><td>${r.reset ? T('contor nou') : r.m3 != null ? `+${nf(r.m3, 2)} ${UM} / ${r.days} ${r.days === 1 ? T('zi') : T('zile')}` : '–'}</td><td><button data-gdel="${r.id}" aria-label="${T('Șterge')}">🗑</button></td></tr>`).join('');
  $('gasbody').innerHTML = `${g.covered_days ? '' : `<div class="gnote">${T('Trece indexul contorului (mc) cu data citirii. Consumul apare după a doua citire.')}</div>`}
    <div class="gstats">${st}</div>
    <div class="chartbox" style="height:220px"><canvas id="chGas"></canvas></div>
    <div class="subh">${T('Consum în funcție de temperatura de afară')}</div>
    ${sc && sc.points.length ? `<div class="chartbox" style="height:240px"><canvas id="chGasT"></canvas></div>` : ''}
    <div class="gnote">${esc(scNote)}</div>
    ${parts.map((x) => `<div class="gnote">${esc(x)}</div>`).join('')}
    <div class="subh">${T('Factură estimată')}</div>
    <div class="row2"><label>${T('De la')} <input type="date" id="bfrom" value="${(BILLP || { from: BILLCFG.default_from }).from}"></label>
      <label>${T('Până la')} <input type="date" id="bto" value="${(BILLP || { to: BILLCFG.default_to }).to}"></label><button id="bcalc">${T('Calculează')}</button></div>
    <div id="billout"></div>
    <div class="subh">${T('Adaugă index')}</div>
    <div class="row2"><input type="date" id="gdate" value="${isoLocal(new Date())}"><input type="number" id="gidx" step="0.001" min="0" inputmode="decimal" placeholder="${T('Index contor (mc)')}"></div>
    <div class="row2"><label><input type="checkbox" id="greset"> ${T('contor nou / resetat')}</label><button class="primary" id="gsave">${T('Salvează indexul')}</button></div>
    <div class="msg" id="gmsg"></div>
    <details style="margin-top:8px"><summary style="cursor:pointer;color:var(--mut)">${T('Citiri salvate și setări')}</summary>
      <table style="margin-top:8px"><thead><tr><th>${T('Data')}</th><th>${T('Index')}</th><th>${T('Consum')}</th><th></th></tr></thead><tbody>${rows || `<tr><td colspan="4" style="color:var(--mut)">${T('Nicio citire.')}</td></tr>`}</tbody></table>
      <div class="subh">${T('Setări')}</div>
      <div class="row2"><label>${T('Preț (lei/mc)')} <input type="number" id="gprice" step="0.001" min="0" inputmode="decimal" value="${c.price ?? ''}"></label>
        <label>${T('Putere calorifică (kWh/mc)')} <input type="number" id="gkwh" step="0.01" min="0" inputmode="decimal" value="${c.kwh ?? ''}"></label></div>
      <div class="row2"><label>${T('Grade-zi de la (°C)')} <input type="number" id="gbase" step="0.5" min="5" max="25" value="${c.hdd_base}"></label><button id="gcfg">${T('Salvează setările')}</button></div>
      <div class="gnote">${T('Prețul și puterea calorifică le găsești pe factura de gaz.')}</div>
      <div class="subh">${T('Setări factură')}</div>
      <div class="gnote">${T('Din factură, la „Calcul preț”: prețurile în lei/MWh fără TVA, pe perioade. „Preț contractual” e cel cu tarife; „plafonat” e prețul conform OUG, dacă apare. Factura folosește cel mai mic dintre ele. Puterea calorifică (kWh/mc) o setezi mai sus.')}</div>
      <div class="row2"><label>${T('TVA (%)')} <input type="number" id="bvat" step="0.1" min="0" max="100" inputmode="decimal" value="${BILLCFG.vat}"></label>
        <label>${T('Ziua de facturare (1–28)')} <input type="number" id="bday" min="1" max="28" inputmode="numeric" value="${BILLCFG.bill_day ?? ''}"></label></div>
      ${BILLCFG.tariffs.map((t, n) => `<div class="row2"><label>${T('Din data')} <input type="date" data-tf="${n}" value="${t.from}"></label>
        <label>${T('Contractual lei/MWh')} <input type="number" data-tc="${n}" step="0.01" min="0" inputmode="decimal" value="${t.contract}"></label>
        <label>${T('Plafonat lei/MWh')} <input type="number" data-tp="${n}" step="0.01" min="0" inputmode="decimal" value="${t.cap ?? ''}"></label>
        <button data-bt="del" data-n="${n}" aria-label="${T('Șterge')}">🗑</button></div>`).join('')}
      <div class="row2"><button data-bt="add">${T('+ Adaugă tarif')}</button><button class="primary" id="bcfgsave">${T('Salvează setările factură')}</button></div>
      <div class="msg" id="gmsg2"></div>
    </details>`;
  const labels = g.series.map((x) => fmtIso(x.d).slice(0, 5));
  const cc = C();
  gasChart = new Chart($('chGas'), { type: 'bar', data: { labels, datasets: [{ label: T('Consum (mc/zi)'), data: g.series.map((x) => x.m3),
      backgroundColor: g.series.map((x) => (x.est ? '#ffb48a' : '#ff8a4c')), borderRadius: 4 }] },
    options: { responsive: true, maintainAspectRatio: false, animation: false,
      scales: { x: { ticks: { color: cc.mut, maxTicksLimit: 8 }, grid: { display: false } }, y: { beginAtZero: true, ticks: { color: cc.mut }, grid: { color: cc.grid }, title: { display: true, text: T('mc / zi'), color: cc.mut } } },
      plugins: { legend: { display: false }, tooltip: { callbacks: { title: (it) => fmtIso(g.series[it[0].dataIndex].d),
        label: (it) => { const x = g.series[it.dataIndex]; return x.m3 == null ? T('fără date') : `${nf(x.m3, 2)} ${UM}${x.est ? ' · ' + T('estimat (medie între două citiri)') : ''}`; } } } } } });
  if (sc && sc.points.length) {
    const xs = sc.points.map((p) => p.t), lo = Math.min(...xs, sc.fit ? sc.fit.base : 99) - 1, hi = Math.max(...xs, sc.fit ? sc.fit.base : -99) + 1;
    const ds = [{ type: 'scatter', label: T('Intervale'), data: sc.points.map((p) => ({ x: p.t, y: p.m3, n: p.n, d: p.d })), backgroundColor: '#ff8a4c', borderColor: '#ff8a4c',
      pointRadius: sc.points.map((p) => 3 + Math.min(5, p.n / 4)), pointHoverRadius: 8 }];
    if (sc.fit) { const f = sc.fit, y = (x) => f.c0 + f.k * Math.max(0, f.base - x);
      ds.push({ type: 'line', label: T('Tendință'), data: [{ x: lo, y: y(lo) }, { x: f.base, y: y(f.base) }, { x: hi, y: y(hi) }], borderColor: cssv('--cool') || '#4aa3ff', borderWidth: 2, pointRadius: 0, fill: false, tension: 0 }); }
    gasTChart = new Chart($('chGasT'), { type: 'scatter', data: { datasets: ds },
      options: { responsive: true, maintainAspectRatio: false, animation: false,
        scales: { x: { type: 'linear', min: lo, max: hi, ticks: { color: cc.mut }, grid: { color: cc.grid }, title: { display: true, text: T('temperatura de afară (°C)'), color: cc.mut } },
          y: { beginAtZero: true, ticks: { color: cc.mut }, grid: { color: cc.grid }, title: { display: true, text: T('mc / zi'), color: cc.mut } } },
        plugins: { legend: { display: false }, tooltip: { callbacks: { title: (it) => it[0].raw.d ? fmtIso(it[0].raw.d) : '',
          label: (it) => it.raw.d ? `${nf(it.raw.y, 2)} ${UM}/${T('zi')} · ${nf(it.raw.x, 1)} °C · ${it.raw.n} ${it.raw.n === 1 ? T('zi') : T('zile')}` : `${nf(it.raw.y, 2)} ${UM}/${T('zi')}` } } } } });
  }
  if (BILLCFG.pcs && BILLCFG.tariffs.length) calcBill(); else $('billout').innerHTML = `<div class="gnote">${T('Ca să vezi factura estimată, completează la Setări factură tarifele din factura ta și puterea calorifică (kWh/mc).')}</div>`;
  const w = $('gaswarn');
  if (g.days_since_last != null && g.days_since_last >= 7) { w.hidden = false; w.textContent = '⛽ ' + T('Ultimul index al contorului e de acum {n} zile. Treci indexul de azi.', { n: g.days_since_last }); } else w.hidden = true;
}


async function calcBill() {
  const f = $('bfrom').value, t = $('bto').value; BILLP = { from: f, to: t };
  const out = $('billout');
  try {
    const b = await api(`/api/gas/bill?date_from=${f}&date_to=${t}`);
    const L = b.lines.map((l) => `<tr><td>${fmtIso(l.from).slice(0, 5)}–${fmtIso(l.to).slice(0, 5)}<br><small style="color:var(--mut)">${nf(l.kwh, 3)} kWh</small></td>
      <td>${nf(l.unit, 5)}${l.basis === 'cap' ? `<br><small style="color:var(--mut)">${T('plafonat')}</small>` : ''}</td><td>${nf(l.net, 2)}</td><td>${nf(l.vat, 2)}</td><td><b>${nf(l.total, 2)}</b></td></tr>`).join('');
    out.innerHTML = `<div class="gnote">${T('Perioada {a} – {b} ({n} zile): {m} {u} × {p} kWh/mc = {k} kWh', { a: fmtIso(b.from), b: fmtIso(b.to), n: b.days, m: nf(b.m3, 2), u: UM, p: nf(b.pcs, 3), k: nf(b.kwh, 3) })}</div>
      <table><thead><tr><th>${T('Perioadă')}</th><th>${T('lei/kWh')}</th><th>${T('Fără TVA')}</th><th>${T('TVA')} ${nf(b.vat_pct, 0)}%</th><th>${T('Total')}</th></tr></thead><tbody>${L}
      <tr><td colspan="2"><b>${T('Total factură')}</b></td><td><b>${nf(b.net, 2)}</b></td><td><b>${nf(b.vat, 2)}</b></td><td><b>${nf(b.total, 2)} lei</b></td></tr></tbody></table>
      ${b.missing_days ? `<div class="gnote" style="color:var(--warn)">${T('Estimare: pentru {n} zile din perioadă nu am încă citire de contor, completate cu media zilelor cunoscute. Treci indexul de la sfârșitul perioadei pentru valoarea exactă.', { n: b.missing_days })}</div>` : ''}`;
  } catch (e) { out.innerHTML = `<div class="gnote">${esc(e.message)}</div>`; }
}
const tariffsRead = () => [...document.querySelectorAll('[data-tf]')].map((el) => ({ from: el.value, contract: +document.querySelector(`[data-tc="${el.dataset.tf}"]`).value,
  cap: document.querySelector(`[data-tp="${el.dataset.tf}"]`).value }));
document.addEventListener('click', async (e) => {
  const b = e.target.closest('#gascard button'); if (!b) return;
  try {
    if (b.id === 'bcalc') await calcBill();
    else if (b.dataset.bt === 'add') { gasFormKeep(); BILLCFG.tariffs.push({ from: isoLocal(new Date()), contract: '', cap: '' }); renderGas(); $('gascard').querySelector('details').open = true; }
    else if (b.dataset.bt === 'del') { gasFormKeep(); BILLCFG.tariffs.splice(+b.dataset.n, 1); renderGas(); $('gascard').querySelector('details').open = true; }
    else if (b.id === 'bcfgsave') await gasSaveAll();
  } catch (err) { gmsg(err.message, 'err'); }
});

document.addEventListener('click', async (e) => {
  const b = e.target.closest('#gascard button'); if (!b) return;
  try {
    if (b.id === 'gsave') {
      const idx = parseFloat($('gidx').value);
      if (!$('gdate').value || Number.isNaN(idx)) { gmsg(T('Completează data și indexul.'), 'err'); return; }
      GAS = await post('/api/gas', { date: $('gdate').value, index: idx, reset: $('greset').checked }); renderGas(); gmsg(T('Index salvat.'), 'ok');
    } else if (b.id === 'gcfg') {
      await gasSaveAll();
    } else if (b.dataset.gdel) {
      if (confirm(T('Ștergi această citire?'))) { GAS = await api('/api/gas/' + b.dataset.gdel, { method: 'DELETE' }); renderGas(); }
    }
  } catch (err) { gmsg(err.message, 'err'); }
});
$('gaswarn').onclick = () => $('gascard').scrollIntoView({ behavior: 'smooth', block: 'start' });

// ---------------------------------------------------------------- Centrală: temperaturi notate manual
let BOIL = null;
const bmsg = (t, cls = '') => { const m = $('bmsg'); if (m) { m.textContent = t; m.className = 'msg ' + cls; } };
const fmtTs = (ts) => new Date(ts * 1000).toLocaleDateString(LOC, { day: '2-digit', month: '2-digit', year: 'numeric' });
async function loadBoiler() {
  try { BOIL = await api('/api/boiler'); renderBoiler(); } catch (e) { $('boilerbody').innerHTML = `<div class="msg err">${esc(e.message)}</div>`; }
}
function renderBoiler() {
  const b = BOIL, L = b.limits;
  const cur = (k, label) => b.current[k] ? `${label}: <b>${nf(b.current[k].v, 1)} °C</b> <small style="color:var(--mut)">${T('din')} ${fmtTs(b.current[k].ts)}</small>` : `${label}: <span style="color:var(--mut)">${T('nenotat')}</span>`;
  const rows = b.history.slice(0, 15).map((r) => `<tr><td>${fmtTs(r.ts)}</td><td>${r.ch != null ? nf(r.ch, 1) : '–'}</td><td>${r.dhw != null ? nf(r.dhw, 1) : '–'}</td><td><button data-bdel="${r.id}" aria-label="${T('Șterge')}">🗑</button></td></tr>`).join('');
  $('boilerbody').innerHTML = `<div class="gnote">${T('Aplicația nu poate citi sau schimba setările centralei. Aici notezi ce ai setat tu pe ea, ca să ai istoricul.')}</div>
    <div>${cur('ch', T('Tur calorifere'))}</div><div>${cur('dhw', T('Apă caldă'))}</div>
    <div class="row2" style="margin-top:10px"><label>${T('Tur calorifere (°C)')} <input type="number" id="bch" step="0.5" min="${L.ch.min}" max="${L.ch.max}" inputmode="decimal" value="${b.current.ch ? b.current.ch.v : ''}"></label>
      <label>${T('Apă caldă (°C)')} <input type="number" id="bdhw" step="0.5" min="${L.dhw.min}" max="${L.dhw.max}" inputmode="decimal" value="${b.current.dhw ? b.current.dhw.v : ''}"></label></div>
    <div class="row2"><button class="primary" id="bsave">${T('Salvează')}</button></div><div class="msg" id="bmsg"></div>
    <details style="margin-top:8px"><summary style="cursor:pointer;color:var(--mut)">${T('Istoric')}</summary>
      <table style="margin-top:8px"><thead><tr><th>${T('Data')}</th><th>${T('Tur (°C)')}</th><th>${T('Apă caldă (°C)')}</th><th></th></tr></thead><tbody>${rows || `<tr><td colspan="4" style="color:var(--mut)">${T('Nicio înregistrare.')}</td></tr>`}</tbody></table></details>`;
}
document.addEventListener('click', async (e) => {
  const x = e.target.closest('#boilercard button'); if (!x) return;
  try {
    if (x.id === 'bsave') {
      const v = (id) => { const n = parseFloat($(id).value); return Number.isNaN(n) ? null : n; };
      const ch = v('bch'), dhw = v('bdhw'), c = BOIL.current;
      const body = { ch: ch != null && (!c.ch || c.ch.v !== ch) ? ch : null, dhw: dhw != null && (!c.dhw || c.dhw.v !== dhw) ? dhw : null };
      if (body.ch == null && body.dhw == null) { bmsg(T('Nicio modificare față de ultima notare.'), 'err'); return; }
      BOIL = await post('/api/boiler', body); renderBoiler(); bmsg(T('Notat.'), 'ok');
    } else if (x.dataset.bdel) {
      if (confirm(T('Ștergi această înregistrare?'))) { BOIL = await api('/api/boiler/' + x.dataset.bdel, { method: 'DELETE' }); renderBoiler(); }
    }
  } catch (err) { bmsg(err.message, 'err'); }
});

// ---------------------------------------------------------------- aranjarea cardurilor
const CARDS = [['now', 'Acum'], ['boostcard', 'Boost'], ['schedcard', 'Program orar'], ['setcard', 'Setări și stare'], ['wcard', 'Meteo exterior'],
  ['c_temp', 'Temperatura și funcționarea centralei'], ['c_run', 'Timp de funcționare centrală'], ['c_cmp', 'Interior vs exterior'],
  ['c_dep', 'Funcționare centrală vs temperatura exterioară'], ['c_cyc', 'Cicluri: pornire → oprire'], ['gascard', 'Consum gaz (contor)'],
  ['boilercard', 'Centrală: temperaturi setate'], ['diagcard', 'Date brute de la termostat (diagnostic)'], ['acctcard', 'Cont și termostate'], ['tgcard', 'Telegram']];
const CARD_TITLE = Object.fromEntries(CARDS);
const NOHIDE = new Set(['acctcard']), NOMIN = new Set(['schedcard', 'diagcard', 'acctcard', 'tgcard']), HASCHART = new Set(['c_temp', 'c_run', 'c_cmp', 'c_dep', 'gascard']);
const DEF_LAYOUT = () => ({ order: CARDS.map((c) => c[0]), hidden: [], min: [], half: [], size: {} });
let LAYOUT = DEF_LAYOUT(), layEdit = false;
try { const c = JSON.parse(localStorage.getItem('layout') || 'null'); if (c && c.order) LAYOUT = c; } catch (e) { /* ignorat */ }

function layoutApply() {
  const root = $('cards'), L = LAYOUT, el = (id) => $(id);
  const order = [...L.order.filter((i) => CARD_TITLE[i]), ...CARDS.map((c) => c[0]).filter((i) => !L.order.includes(i))];
  order.forEach((id) => { if (el(id)) root.appendChild(el(id)); });
  root.querySelectorAll('.cardtools,.cardbar').forEach((n) => n.remove());
  const vis = order.filter((id) => !L.hidden.includes(id));
  order.forEach((id) => {
    const c = el(id); if (!c) return;
    const hid = L.hidden.includes(id), min = L.min.includes(id) && !NOMIN.has(id);
    c.classList.toggle('hid', hid);
    c.classList.toggle('min', min);
    c.classList.toggle('half', L.half.includes(id));
    c.classList.toggle('sz-s', L.size[id] === 's'); c.classList.toggle('sz-l', L.size[id] === 'l');
    if (min && !layEdit) {
      const b = document.createElement('button'); b.className = 'cardbar'; b.dataset.lay = 'min'; b.dataset.id = id;
      b.innerHTML = `<span>${esc(T(CARD_TITLE[id]))}</span><span>▸</span>`; c.prepend(b);
    }
    if (layEdit && !hid) {
      const i = vis.indexOf(id), t = document.createElement('div'); t.className = 'cardtools';
      const btn = (act, label, txt, on) => `<button data-lay="${act}" data-id="${id}" aria-label="${esc(T(label))}" title="${esc(T(label))}" class="${on ? 'on' : ''}">${txt}</button>`;
      t.innerHTML = `<b>${esc(T(CARD_TITLE[id]))}</b>${btn('up', 'Mută mai sus', '▲')}${btn('down', 'Mută mai jos', '▼')}`
        + (NOHIDE.has(id) ? '' : btn('hide', 'Ascunde', '🙈'))
        + (NOMIN.has(id) ? '' : btn('min', 'Minimizează', '▁', min))
        + btn('half', 'Jumătate de lățime (pe ecran lat)', '◧', L.half.includes(id))
        + (HASCHART.has(id) ? btn('sz-s', 'Grafic mic', 'S', L.size[id] === 's') + btn('sz-m', 'Grafic mediu', 'M', !L.size[id]) + btn('sz-l', 'Grafic mare', 'L', L.size[id] === 'l') : '');
      t.querySelector('[data-lay=up]').disabled = i <= 0; t.querySelector('[data-lay=down]').disabled = i >= vis.length - 1;
      c.prepend(t);
    }
  });
  document.body.classList.toggle('wide', L.half.some((i) => !L.hidden.includes(i)));
  document.body.classList.toggle('gashidden', L.hidden.includes('gascard'));
  const hl = $('hiddenlist'), hs = L.hidden.filter((i) => CARD_TITLE[i]);
  hl.hidden = !(layEdit && hs.length);
  $('hiddenitems').innerHTML = hs.map((i) => `<div class="hiddenitem"><span>${esc(T(CARD_TITLE[i]))}</span><button data-lay="show" data-id="${i}">${T('Arată')}</button></div>`).join('');
  $('layoutbar').hidden = !layEdit;
  $('layoutbtn').classList.toggle('on', layEdit);
  window.dispatchEvent(new Event('resize'));
}

let laySaveT = null;
function laySave() {
  try { localStorage.setItem('layout', JSON.stringify(LAYOUT)); } catch (e) { /* ignorat */ }
  clearTimeout(laySaveT);
  laySaveT = setTimeout(() => { post('/api/layout', { layout: LAYOUT }).then((l) => { LAYOUT = l; try { localStorage.setItem('layout', JSON.stringify(l)); } catch (e) { /* ignorat */ } }).catch(() => {}); }, 400);
}
const layTog = (arr, id, on) => { const i = arr.indexOf(id); if (on === undefined) on = i < 0; if (on && i < 0) arr.push(id); if (!on && i >= 0) arr.splice(i, 1); };

document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-lay]'); if (!b) return;
  const id = b.dataset.id, L = LAYOUT, act = b.dataset.lay;
  if (act === 'min' && !layEdit) { layTog(L.min, id); }
  else if (act === 'up' || act === 'down') {
    const vis = L.order.filter((i) => !L.hidden.includes(i)), k = vis.indexOf(id), o = vis[k + (act === 'up' ? -1 : 1)];
    if (o) { const a = L.order.indexOf(id), c = L.order.indexOf(o); [L.order[a], L.order[c]] = [L.order[c], L.order[a]]; }
  } else if (act === 'hide') layTog(L.hidden, id, true);
  else if (act === 'show') layTog(L.hidden, id, false);
  else if (act === 'min') layTog(L.min, id);
  else if (act === 'half') layTog(L.half, id);
  else if (act === 'sz-s') L.size[id] = 's';
  else if (act === 'sz-l') L.size[id] = 'l';
  else if (act === 'sz-m') delete L.size[id];
  layoutApply(); laySave();
  if (act === 'up' || act === 'down') $(id).scrollIntoView({ block: 'nearest', behavior: 'smooth' });
});
$('layoutbtn').onclick = () => { layEdit = !layEdit; layoutApply(); if (layEdit) $('layoutbar').scrollIntoView({ block: 'nearest', behavior: 'smooth' }); };
$('laydone').onclick = () => { layEdit = false; layoutApply(); };
$('layreset').onclick = async () => {
  if (!confirm(T('Resetezi aranjarea cardurilor la cea implicită?'))) return;
  LAYOUT = DEF_LAYOUT(); layoutApply();
  try { localStorage.removeItem('layout'); await api('/api/layout', { method: 'DELETE' }); } catch (err) { /* ignorat */ }
};
layoutApply();
api('/api/layout').then((l) => { LAYOUT = l; try { localStorage.setItem('layout', JSON.stringify(l)); } catch (e) { /* ignorat */ } layoutApply(); }).catch(() => { /* 401 -> login */ });

function startAll() {
  loadWeather();
  setInterval(() => loadWeather(), 30 * 60 * 1000);
  loadState(); loadAll(); loadSchedule(); loadGas(); loadBoiler();
  setInterval(loadState, 30000);
  setInterval(() => { for (const k of Object.keys(charts)) if (charts[k].range !== 'custom' && charts[k].dayOffset === 0) loaders[k](); }, 120000);
}
loadMe().then((me) => { if (me.thermostats.length) startAll(); else $('acct').open = true; }).catch(() => { /* 401 -> pagina de login */ });
