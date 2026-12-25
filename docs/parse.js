// Lists the plug-ins in a Live set. Runs in a worker, so big sets do not freeze the page.
const TRACK = 'MidiTrack|AudioTrack|GroupTrack|ReturnTrack|MasterTrack|MainTrack|PreHearTrack';
const LIMIT = 700e6; // characters; browsers cannot hold much more in one string

const unescape = s => s.replace(/&(?:#x([0-9a-f]+)|#(\d+)|(\w+));/gi, (m, hex, dec, name) =>
  hex ? String.fromCodePoint(parseInt(hex, 16)) : dec ? String.fromCodePoint(+dec)
    : { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" }[name] ?? m);

const value = (xml, tag) => {
  const m = xml.match(new RegExp(`<${tag} Value="([^"]*)"`));
  return m ? unescape(m[1]) : '';
};

function parseSet(xml) {
  if (!/^\uFEFF?\s*(<\?xml[^>]*>\s*)?<Ableton\s/.test(xml.slice(0, 1000))) throw new Error('not a set');
  const found = [];
  let track = '', named = true;
  const scan = new RegExp(`<(${TRACK}) Id=|<(MasterTrack|MainTrack|PreHearTrack)[ >]|<EffectiveName Value="([^"]*)"|<(Vst|Vst3|Au)PluginInfo[ >]`, 'g');
  for (let m; (m = scan.exec(xml));) {
    if (m[1] || m[2]) {
      [track, named] = [m[1] || m[2], false];
    } else if (m[3] !== undefined) {
      if (!named) [track, named] = [unescape(m[3]), true]; // the first name in a track is its own
    } else {
      const end = xml.indexOf(`</${m[4]}PluginInfo>`, m.index);
      if (end < 0) continue;
      let info = xml.slice(m.index, end);
      const preset = info.lastIndexOf('</Preset>'); // the name before this is the preset's
      if (m[4] !== 'Vst' && preset >= 0) info = info.slice(preset);
      const name = value(info, m[4] === 'Vst' ? 'PlugName' : 'Name');
      found.push({ format: { Vst: 'VST2', Vst3: 'VST3', Au: 'AU' }[m[4]], name: name || 'Unnamed plug-in', track });
      scan.lastIndex = end;
    }
  }
  return found;
}

async function readSet(blob) {
  const head = new Uint8Array(await blob.slice(0, 2).arrayBuffer());
  const zipped = head[0] === 0x1f && head[1] === 0x8b;
  const stream = zipped ? blob.stream().pipeThrough(new DecompressionStream('gzip')) : blob.stream();
  const reader = stream.pipeThrough(new TextDecoderStream()).getReader();
  const parts = [];
  let size = 0;
  for (let r; !(r = await reader.read()).done;) {
    if (!parts.length && !r.value.trimStart().startsWith('<')) throw new Error('not a set');
    parts.push(r.value);
    if ((size += r.value.length) > LIMIT) throw new Error('too big');
  }
  return parseSet(parts.join(''));
}

if (typeof WorkerGlobalScope !== 'undefined') {
  onmessage = async e => {
    try {
      postMessage({ plugins: await readSet(e.data) });
    } catch (err) {
      postMessage({ error: err.message === 'too big' ? 'big' : 'bad' });
    }
  };
}
