const $ = s => document.querySelector(s);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};
const TESTED = new Set(['diva', 'vital']);
const NEWER = { 'massive x': 'Massive XL' };
const clean = n => n.replace(/[\s_\-([]*(x64|x86_64|x86|64[ -]?bit|vst[23]?)[)\]]*(?=$|[\s_\-([])/gi, '').trim() || n;

const drop = $('#drop'), input = $('#file'), out = $('#result');
let job = 0, worker;

function check(blob, name) {
  const mine = ++job;
  worker?.terminate();
  if (!('DecompressionStream' in window)) return fail('Please update your browser first.');
  drop.classList.add('busy');
  $('#drop-title').textContent = 'Checking…';
  worker = new Worker('parse.js');
  const finish = d => {
    if (mine !== job) return;
    worker.terminate();
    reset();
    d.plugins ? show(d.plugins, name)
      : fail(d.error === 'big' ? 'This set is too big for the browser. The app can open it.' : 'That is not a Live set. Choose an .als file.');
  };
  worker.onmessage = e => finish(e.data);
  worker.onerror = () => finish({ error: 'bad' });
  worker.postMessage(blob);
}

function reset() {
  drop.classList.remove('busy');
  $('#drop-title').textContent = 'Drop your .als here';
  input.value = '';
}

function fail(text) {
  reset();
  out.replaceChildren(el('p', 'error', text));
  reveal();
}

function reveal() {
  out.hidden = false;
  out.focus({ preventScroll: true });
  out.scrollIntoView({ block: 'nearest', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
}

function lane(p) {
  const row = el('li', 'lane ' + p.kind);
  const head = el('div', 'head');
  head.append(el('strong', '', p.label), el('span', 'note', p.note));
  const clips = el('ul', 'clips');
  clips.setAttribute('aria-label', 'Tracks');
  for (const [t, n] of p.tracks) clips.append(el('li', '', n > 1 ? `${t} ×${n}` : t));
  row.append(head, clips);
  return row;
}

function show(plugins, name) {
  const groups = new Map();
  for (const p of plugins) {
    const label = clean(p.name), key = p.format + label.toLowerCase();
    if (!groups.has(key)) groups.set(key, { ...p, label, tracks: new Map() });
    const t = groups.get(key).tracks;
    t.set(p.track, (t.get(p.track) || 0) + 1);
  }
  const all = [...groups.values()], old = all.filter(p => p.format === 'VST2');
  for (const p of old) {
    p.kind = 'old';
    p.note = TESTED.has(p.label.toLowerCase()) ? `Get ${p.label} VST3. Tested.` : `Get ${p.label} VST3, if there is one.`;
  }
  const newer = all.filter(p => p.format === 'VST3' && NEWER[p.label.toLowerCase()]);
  for (const p of newer) {
    p.kind = 'newer';
    p.note = `Missing? Get ${NEWER[p.label.toLowerCase()]}. Tested.`;
  }
  const count = f => all.filter(p => p.format === f).length;
  const s = n => (n === 1 ? '' : 's');
  const title = el('h2', '', old.length ? `${old.length} VST2 plug-in${s(old.length)}` : 'No VST2 plug-ins');
  const lanes = el('ul', 'lanes');
  lanes.append(...old.map(lane), ...newer.map(lane));
  const vst3 = count('VST3') - newer.length;
  const rest = [vst3 && `${vst3} other VST3${s(vst3)}`, count('AU') && `${count('AU')} Audio Unit${s(count('AU'))} (not converted)`].filter(Boolean);
  out.replaceChildren(el('p', 'file', name), title);
  if (lanes.children.length) out.append(lanes);
  if (rest.length) out.append(el('p', 'rest', `Also in this set: ${rest.join(', ')}.`));
  if (old.length || newer.length) out.append(el('p', 'rest', 'The app checks which ones are missing on your computer.'));
  reveal();
}

input.addEventListener('change', () => input.files[0] && check(input.files[0], input.files[0].name));
$('#sample').addEventListener('click', async () => {
  try {
    const r = await fetch('sample.als');
    if (!r.ok) throw 0;
    check(await r.blob(), 'Example set');
  } catch {
    fail('The example could not be loaded.');
  }
});

let depth = 0;
const files = e => e.dataTransfer?.types.includes('Files');
addEventListener('dragenter', e => { if (files(e)) { depth++; document.body.classList.add('over'); } });
addEventListener('dragleave', e => { if (files(e) && --depth <= 0) { depth = 0; document.body.classList.remove('over'); } });
addEventListener('dragover', e => { if (files(e)) e.preventDefault(); });
addEventListener('drop', e => {
  if (!files(e)) return;
  e.preventDefault();
  depth = 0;
  document.body.classList.remove('over');
  const f = e.dataTransfer.files[0];
  if (f) check(f, f.name);
});
