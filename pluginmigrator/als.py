"""Read and surgically edit Live Sets (.als = gzipped XML).

Edits are made on the text, not on a re-serialised tree, so every byte that is
not part of a migrated device stays exactly as Live wrote it.
"""
import gzip
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from xml.sax.saxutils import escape, unescape

DEVICE = re.compile(r'<PluginDevice .*?</PluginDevice>', re.S)
PARAM = re.compile(r'<PluginFloatParameter .*?</PluginFloatParameter>', re.S)
UNUSED_ID, UNUSED_INDEX = -1, 1073741823  # Live's marker for a free parameter slot
TRACKS = {'MidiTrack', 'AudioTrack', 'GroupTrack', 'ReturnTrack', 'MasterTrack', 'MainTrack', 'PreHearTrack'}


def value(text, tag, default=None):
    m = re.search(rf'<{re.escape(tag)} Value="([^"]*)"', text)
    return unescape(m[1], {'&quot;': '"', '&apos;': "'"}) if m else default


def attr(s):
    return escape(str(s), {'"': '&quot;'})


@dataclass
class Param:
    name: str
    id: int
    value: float
    automated: bool


@dataclass
class Vst2Device:
    index: int            # position among all PluginDevices in the set
    track: str
    name: str
    path: str
    uid: int
    is_instrument: bool
    chunk_type: int
    param_count: int
    program_count: int
    plugin_version: int
    buffer: bytes
    params: list = field(default_factory=list)

    @property
    def key(self):
        return 'vst2', self.uid


@dataclass
class Vst3Device:
    index: int
    track: str
    name: str
    cid: str              # 32 upper-case hex digits
    is_instrument: bool
    processor: bytes
    controller: bytes
    params: list = field(default_factory=list)

    @property
    def key(self):
        return 'vst3', self.cid


class LiveSet:
    def __init__(self, path):
        with open(path, 'rb') as f:
            raw = f.read()
        self.text = (gzip.decompress(raw) if raw[:2] == b'\x1f\x8b' else raw).decode('utf-8')
        root = ET.fromstring(self.text)
        if root.tag != 'Ableton':
            raise ValueError('This is not an Ableton Live Set.')
        self.creator = root.get('Creator', '?')
        self.targets = {e.get('Value') for e in root.iter('PointeeId')}
        self.tracks = []
        self._walk(root, '')
        self.matches = list(DEVICE.finditer(self.text))
        if len(self.matches) != len(self.tracks):
            raise ValueError('Unexpected plug-in layout in this set; refusing to touch it.')
        self.vst2 = [self._parse(i, m[0]) for i, m in enumerate(self.matches) if '<VstPluginInfo ' in m[0]]
        self.vst3 = [self._parse_vst3(i, m[0]) for i, m in enumerate(self.matches) if '<Vst3PluginInfo ' in m[0]]

    def _walk(self, node, track):
        if node.tag in TRACKS:
            n = node.find('Name/EffectiveName')
            track = n.get('Value') if n is not None else node.tag
        if node.tag == 'PluginDevice':
            self.tracks.append(track)
        for child in node:
            self._walk(child, track)

    def _parse(self, i, x):
        info = re.search(r'<VstPluginInfo .*?</VstPluginInfo>', x, re.S)[0]
        preset = re.search(r'<VstPreset .*?</VstPreset>', info, re.S)
        preset = preset[0] if preset else ''
        buf = re.search(r'<Buffer>(.*?)</Buffer>', preset, re.S)
        branch = value(x, 'BranchDeviceId', '')
        return Vst2Device(
            index=i, track=self.tracks[i], name=value(info, 'PlugName', ''), path=value(info, 'Path', ''),
            uid=int(value(info, 'UniqueId', 0)) & 0xFFFFFFFF,
            is_instrument=':instr:' in branch or (not branch and value(info, 'Category') == '2'),
            chunk_type=int(value(preset, 'Type', 0)) & 0xFFFFFFFF,
            param_count=int(value(preset, 'ParameterCount', 0)),
            program_count=int(value(preset, 'ProgramCount', 1)),
            plugin_version=int(value(preset, 'PluginVersion', 1)) & 0xFFFFFFFF,
            buffer=bytes.fromhex(''.join(buf[1].split())) if buf else b'', params=self._params(x))

    def _params(self, x):
        params = []
        for p in PARAM.findall(x):
            pid = int(value(p, 'ParameterId', UNUSED_ID))
            if pid != UNUSED_ID:
                ids = re.findall(r'<(?:Automation|Modulation)Target Id="(\d+)"', p)
                params.append(Param(value(p, 'ParameterName', ''), pid, float(value(p, 'Manual', 0)),
                                    any(t in self.targets for t in ids)))
        return params

    def _parse_vst3(self, i, x):
        info = re.search(r'<Vst3PluginInfo .*?</Vst3PluginInfo>', x, re.S)[0]
        own = info[info.rindex('</Preset>') if '</Preset>' in info else 0:]  # after the preset: the plug-in itself
        cid = ''.join(f'{int(value(own, f"Fields.{n}", 0)) & 0xFFFFFFFF:08X}' for n in range(4))

        def blob(tag):
            m = re.search(rf'<{tag}>(.*?)</{tag}>', info, re.S)
            return bytes.fromhex(''.join(m[1].split())) if m else b''
        return Vst3Device(index=i, track=self.tracks[i], name=value(own, 'Name', ''), cid=cid,
                          is_instrument=value(own, 'DeviceType') == '1', processor=blob('ProcessorState'),
                          controller=blob('ControllerState'), params=self._params(x))

    def write(self, path, replacements):
        """Write a new set in which device `index` is replaced by the given text."""
        out, pos = [], 0
        for i, m in enumerate(self.matches):
            if i in replacements:
                out += [self.text[pos:m.start()], replacements[i]]
                pos = m.end()
        text = ''.join(out) + self.text[pos:]
        ET.fromstring(text)  # never write something that does not parse
        with open(path, 'xb') as f:  # 'x': never overwrite
            f.write(gzip.compress(text.encode('utf-8')))


def _uid(t, plugin):
    words = [int.from_bytes(bytes.fromhex(plugin.cid[i:i + 8]), 'big', signed=True) for i in (0, 8, 16, 24)]
    return [t + '<Uid>', *(f'{t}\t<Fields.{i} Value="{w}" />' for i, w in enumerate(words)), t + '</Uid>']


def _blob(t, tag, data):
    if not data:
        return [f'{t}<{tag} />']
    h = data.hex().upper()
    return [f'{t}<{tag}>', *(t + '\t' + h[i:i + 80] for i in range(0, len(h), 80)), f'{t}</{tag}>']


def _rewire(new, plugin, id_map):
    """Point the device's identity and its parameter slots at the new plug-in."""
    c = plugin.cid.lower()
    dev = f'device:vst3:{"instr" if plugin.is_instrument else "audiofx"}:{c[:8]}-{c[8:12]}-{c[12:16]}-{c[16:20]}-{c[20:]}'
    new = re.sub(r'(<BranchDeviceId Value=")device:vst3?:[^"]*"', lambda m: m[1] + dev + '"', new)
    new = re.sub(r'(<BrowserContentPath Value=")[^"]*"', r'\1"', new)

    def param(m):
        p = m[0]
        pid = int(value(p, 'ParameterId', UNUSED_ID))
        if pid == UNUSED_ID:
            return p
        nid = id_map.get(pid)
        p = p.replace(f'<ParameterId Value="{pid}"', f'<ParameterId Value="{UNUSED_ID if nid is None else nid}"')
        return p if nid is not None else re.sub(r'<VisualIndex Value="\d+"', f'<VisualIndex Value="{UNUSED_INDEX}"', p)
    return PARAM.sub(param, new)


def swap_vst3(xml, plugin, processor, controller, id_map):
    """Turn one VST3 <PluginDevice> into another VST3."""
    nl = '\r\n' if '\r\n' in xml else '\n'
    old = re.search(r'<Vst3PluginInfo .*?</Vst3PluginInfo>', xml, re.S)
    body = re.sub(r'([ \t]*)<Uid>.*?</Uid>', lambda m: nl.join(_uid(m[1], plugin)), old[0], flags=re.S)
    for tag, data in (('ProcessorState', processor), ('ControllerState', controller)):
        body = re.sub(rf'([ \t]*)(?:<{tag} />|<{tag}>.*?</{tag}>)', lambda m: nl.join(_blob(m[1], tag, data)), body, flags=re.S)
    body = re.sub(r'<DeviceType Value="\d+"', f'<DeviceType Value="{1 if plugin.is_instrument else 2}"', body)
    at = body.rindex('</Preset>')  # the name before this is the preset's
    body = body[:at] + re.sub(r'<Name Value="[^"]*"', lambda m: f'<Name Value="{attr(plugin.name)}"', body[at:], count=1)
    return _rewire(xml[:old.start()] + body + xml[old.end():], plugin, id_map)


def to_vst3(xml, plugin, processor, controller, id_map):
    """Rewrite one VST2 <PluginDevice> as VST3. `id_map`: VST2 index -> VST3 parameter ID."""
    nl = '\r\n' if '\r\n' in xml else '\n'
    old = re.search(r'([ \t]*)<VstPluginInfo .*?</VstPluginInfo>', xml, re.S)
    t0, t1, t2, t3 = (old[1] + '\t' * n for n in range(4))
    kind = 1 if plugin.is_instrument else 2

    body = old[0]
    lines = [re.search(r'<VstPluginInfo [^>]*>', body)[0].replace('<Vst', '<Vst3', 1)]
    lines[0] = t0 + lines[0]
    for tag in ('WinPosX', 'WinPosY', 'NumAudioInputs', 'NumAudioOutputs', 'IsPlaceholderDevice'):
        if (v := value(body, tag)) is not None:
            lines.append(f'{t1}<{tag} Value="{v}" />')
    preset = re.search(r'<VstPreset (Id="\d+")>(.*?)[ \t]*<Type Value=', body, re.S)
    lines += [t1 + '<Preset>', f'{t2}<Vst3Preset {preset[1]}>' + preset[2].rstrip()]
    lines += _uid(t3, plugin) + [f'{t3}<DeviceType Value="{kind}" />']
    lines += _blob(t3, 'ProcessorState', processor) + _blob(t3, 'ControllerState', controller)
    name = re.search(r'<Name Value="([^"]*)"', body[preset.end():])
    lines += [f'{t3}<Name Value="{name[1] if name else ""}" />', t3 + '<PresetRef />', t2 + '</Vst3Preset>', t1 + '</Preset>']
    lines += [f'{t1}<Name Value="{attr(plugin.name)}" />'] + _uid(t1, plugin)
    lines += [f'{t1}<DeviceType Value="{kind}" />', t0 + '</Vst3PluginInfo>']
    new = xml[:old.start()] + nl.join(lines) + xml[old.end():]
    return _rewire(new, plugin, id_map)
