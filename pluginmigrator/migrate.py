"""Plan and carry out a migration."""
import re
import struct
from dataclasses import dataclass, field, replace
from pathlib import Path

from .als import LiveSet, Vst3Device, swap_vst3, to_vst3
from .plugins import Inventory, ProbeError, intel_only, probe

FBCH, FPCH = 0x46424368, 0x46504368
VSTW = b'VstW' + struct.pack('>III', 8, 1, 0)

# Outcomes, best first
VERIFIED = 'Patch loaded'
UNCONFIRMED = 'Check this one by ear'
DEFAULTS = 'Replaced, but the patch was lost'
SKIPPED = 'Not migrated'
PRESENT = 'Still installed, left alone'


def fxb(dev):
    """The FXB/FXP stream Steinberg specifies for handing VST2 state to a VST3."""
    uid, ver, buf = dev.uid, dev.plugin_version, dev.buffer
    if dev.chunk_type == FPCH:
        body = b'FPCh' + struct.pack('>IIII', 1, uid, ver, dev.param_count) + bytes(28)
    else:
        body = b'FBCh' + struct.pack('>IIII', 2, uid, ver, dev.program_count) + bytes(128)
    body += struct.pack('>I', len(buf)) + buf
    return b'CcnK' + struct.pack('>I', len(body)) + body


def parameter_dump(dev):
    """Values if Live stored a plain parameter list (plug-in without chunk support), else None."""
    b, n = dev.buffer, dev.param_count
    if n and len(b) == 42 + 4 * n and struct.unpack_from('<QQ', b) == (22, 16):
        return list(struct.unpack_from(f'<{n}f', b, 24))
    return None


def map_parameters(params, vst3_params):
    """VST2 index -> VST3 ID, by unique name, using ID/position to settle duplicates. None = unknown."""
    def key(s):
        return re.sub(r'[\W_]+', '', s.casefold())
    out = {}
    for p in params:
        k = key(p.name)
        at = vst3_params[p.id] if p.id < len(vst3_params) else None
        hits = [q for q in vst3_params if key(q['title']) == k] if k else []
        if len(hits) != 1:
            hits = [q for q in hits if q['id'] == p.id] or [q for q in hits if q is at]
        if len(hits) != 1 and k and at:  # VST2 names are often truncated or prefixed with a module name
            t = key(at['title'])
            if len(t) > 2 and (t.startswith(k) or k.startswith(t) or k.endswith(t)):
                hits = [at]
        out[p.id] = hits[0]['id'] if len(hits) == 1 else None
    used = [v for v in out.values() if v is not None]
    return {k: (v if used.count(v) == 1 else None) for k, v in out.items()}


@dataclass
class Item:
    dev: object
    plugin: object = None
    reason: str = ''
    certain: bool = False
    status: str = ''
    notes: list = field(default_factory=list)


class Migration:
    def __init__(self, path, inventory=None, log=lambda s: None):
        self.path, self.log = Path(path), log
        self.set = LiveSet(path)
        self.inv = inventory or Inventory(log)
        self.items = []
        self._reference = {}
        for d in self.set.vst2:
            if self.inv.is_missing(d):
                self.items.append(Item(d, *self.inv.find(d)))
            else:
                self.items.append(Item(d, reason='nothing to do', status=PRESENT))
        self.items += [Item(d, *self.inv.find(d)) for d in self.set.vst3 if self.inv.is_missing(d)]
        self.items.sort(key=lambda i: i.dev.index)

    def _values(self, r):
        return {p['id']: p['value'] for p in r['params']}

    def _baseline(self, plugin):
        if plugin.cid not in self._reference:
            self._reference[plugin.cid] = probe(plugin.path, 'load', plugin.cid)
        return self._reference[plugin.cid]

    @staticmethod
    def _content_moved(plugin, clean, r):
        """Patches can differ only in samples or wavetables. Ignore plug-ins whose saves always differ."""
        return r['processor'] != clean['processor'] and \
            probe(plugin.path, 'load', plugin.cid)['processor'] == clean['processor']

    def _carry_state(self, item):
        """-> (status, processor, controller, vst3 parameters)"""
        dev, plugin = item.dev, item.plugin
        clean = self._baseline(plugin)
        default = DEFAULTS, clean['processor'], clean['controller'], clean['params']
        if isinstance(dev, Vst3Device):
            return self._try(item, clean, [dev.processor] if dev.processor else [], default,
                             **({'controller': dev.controller} if dev.controller else {}))
        dump = parameter_dump(dev)
        if dump is not None:
            item.notes.append('This plug-in did not save a full patch in the set. Set these knobs again by hand: ' + ', '.join(
                f'{next((p.name for p in dev.params if p.id == i), f"#{i}")} = {v:.4g}' for i, v in enumerate(dump)))
            return default
        if not dev.buffer:
            item.notes.append('The set contains no saved patch for this plug-in.')
            return default
        stream = fxb(dev)
        derived = plugin.cid.startswith('565354')
        candidates = [VSTW + stream, stream, dev.buffer] if derived or not plugin.cid.startswith('ABCDEF01') \
            else [dev.buffer, VSTW + stream, stream]
        return self._try(item, clean, candidates, default)

    def _try(self, item, clean, candidates, default, **extra):
        """Load the old state in each format until one visibly changes the plug-in."""
        plugin, base, accepted = item.plugin, self._values(clean), None
        for state in candidates:
            try:
                r = probe(plugin.path, 'load', plugin.cid, state=state, **extra)
            except ProbeError as e:
                self.log(f'{plugin.name}: one state format was rejected ({e})')
                continue
            if r['set_state'] != 0 or len(r['dialogs']) > len(clean['dialogs']):
                self.log(f'{plugin.name}: one state format was rejected. ' + ' '.join(r['dialogs']))
                continue
            now = self._values(r)
            if now != base or self._content_moved(plugin, clean, r):
                # Store what the plug-in itself saves: its native VST3 format, by construction.
                return VERIFIED, r['processor'] or state, r['controller'], r['params']
            accepted = accepted or (UNCONFIRMED, state, extra.get('controller', b''), r['params'])
        if accepted:
            item.notes.append('The plug-in took the old patch but nothing changed. Either it was the default sound, or this '
                              'plug-in is older than the version that saved the patch: update it, then open the new '
                              'set. The original patch data is kept in it.')
            return accepted
        item.notes.append('The VST3 could not read the old patch, so it starts with its default sound.')
        return default

    def output_path(self):
        base = self.path.with_name(self.path.stem + ' (VST3)')
        n, p = 2, base.with_name(base.name + '.als')
        while p.exists():
            n, p = n + 1, base.with_name(f'{base.name} {n}.als')
        return p

    def run(self, progress=lambda item: None):
        """Migrate every item that has a plug-in. Returns the new file's path, or None."""
        new = {}
        for item in self.items:
            if item.status == PRESENT:
                continue
            item.notes = []
            if not item.plugin:
                item.status = SKIPPED
                progress(item)
                continue
            try:
                item.status, proc, ctl, params = self._carry_state(item)
            except ProbeError as e:
                item.status, item.notes = SKIPPED, [f'{item.plugin.name}: {e}']
                progress(item)
                continue
            if intel_only(item.plugin.path):
                item.notes.append(f'{item.plugin.name} is an Intel-only plug-in: Live shows it only when opened with '
                                  'Rosetta. Update the plug-in to use it in Live on Apple silicon.')
            old_vst3 = isinstance(item.dev, Vst3Device)
            ids = map_parameters(item.dev.params, params)
            if old_vst3 and item.certain:  # a declared successor keeps the parameter IDs
                known = {p['id'] for p in params}
                ids = {p.id: p.id if p.id in known else ids[p.id] for p in item.dev.params}
            for p in item.dev.params:
                if ids[p.id] is None:
                    item.notes.append(f'The knob "{p.name}" could not be matched in the VST3' +
                                      ('; assign its automation again in Live.' if p.automated else '.'))
            plugin = item.plugin
            if plugin.is_instrument is None:  # the plug-in did not say; it takes the place of the VST2
                plugin = replace(plugin, is_instrument=item.dev.is_instrument)
            new[item.dev.index] = (swap_vst3 if old_vst3 else to_vst3)(self.set.matches[item.dev.index][0], plugin, proc, ctl, ids)
            progress(item)
        if not new:
            return None
        out = self.output_path()
        self.set.write(out, new)
        check = LiveSet(out)
        if len(check.matches) != len(self.set.matches) or \
                len(check.vst2) != len(self.set.vst2) - sum(d.index in new for d in self.set.vst2) or \
                len(check.vst2) + len(check.vst3) != len(self.set.vst2) + len(self.set.vst3):
            raise RuntimeError(f'Self-check failed; do not use {out}')
        return out
