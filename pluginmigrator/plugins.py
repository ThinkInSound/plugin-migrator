"""Which plug-ins are installed, and which VST3 is the successor of a given VST2."""
import json
import os
import platform
import plistlib
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .als import Vst3Device

HERE = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent.parent))
MAC = sys.platform == 'darwin'
NATIVE = 'arm64' if MAC and platform.machine() == 'arm64' else 'x86_64'
TARGETS = {'arm64': 'aarch64-apple-darwin', 'x86_64': 'x86_64-apple-darwin'} if MAC else {'x86_64': 'x86_64-pc-windows-msvc'}
EXE = '' if MAC else '.exe'
if MAC:
    VST3_FOLDERS = [Path('/Library/Audio/Plug-Ins/VST3'), Path.home() / 'Library/Audio/Plug-Ins/VST3']
    LIVE_DATABASE = Path.home() / 'Library/Application Support/Ableton/Live Database'
else:
    VST3_FOLDERS = [Path(os.environ.get('CommonProgramFiles', 'C:/Program Files/Common Files')) / 'VST3']
    LIVE_DATABASE = Path(os.environ.get('LOCALAPPDATA', '')) / 'Ableton/Live Database'


class ProbeError(Exception):
    pass


@dataclass
class Vst3:
    cid: str              # 32 upper-case hex digits
    name: str
    path: str
    is_instrument: 'bool | None' = None
    vendor: str = ''
    replaces: set = field(default_factory=set)  # class IDs this plug-in declares it supersedes


def binary_of(path):
    p = Path(path)
    if not MAC:
        return p / 'Contents/x86_64-win' / p.name if p.is_dir() else p
    try:
        name = plistlib.loads((p / 'Contents/Info.plist').read_bytes())['CFBundleExecutable']
    except (OSError, KeyError, ValueError, plistlib.InvalidFileException):
        name = p.stem
    return p / 'Contents/MacOS' / name


def architectures(path):
    """The processor types a plug-in was built for. Windows plug-ins are taken to be x64."""
    if not MAC:
        return {'x86_64'}
    names = {0x01000007: 'x86_64', 0x0100000C: 'arm64'}
    try:
        with open(binary_of(path), 'rb') as f:
            head = f.read(4096)
        magic, n = struct.unpack_from('>II', head)
        if magic in (0xCAFEBABE, 0xCAFEBABF):  # universal: one entry per architecture
            size = 20 if magic == 0xCAFEBABE else 32
            types = [struct.unpack_from('>I', head, 8 + i * size)[0] for i in range(n)]
        elif magic == 0xCFFAEDFE:
            types = [struct.unpack_from('<I', head, 4)[0]]
        else:
            types = []
    except (OSError, struct.error):
        return set()
    return {names[t] for t in types if t in names}


def intel_only(path):
    """True if Live can load this plug-in only when it runs under Rosetta."""
    return NATIVE == 'arm64' and architectures(path) == {'x86_64'}


def helper(path):
    """The probe that matches the plug-in's architecture, native if there is a choice."""
    arch = NATIVE if NATIVE in architectures(path) or not MAC else 'x86_64'
    for p in (HERE / f'vst3probe-{arch}{EXE}', HERE / f'vst3probe{EXE}',
              HERE / f'probe/target/{TARGETS[arch]}/release/vst3probe{EXE}'):
        if p.exists():
            return p
    raise ProbeError(f'vst3probe{EXE} is missing; build it with: cd probe; cargo {"mac" if MAC else "win"}')


def probe(path, *args, state=None, controller=None, timeout=60):
    """Run the plug-in in a throw-away process: a crash or hang there cannot hurt us."""
    exe = helper(path)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        cmd = [str(exe), str(path if MAC else binary_of(path)), d, *args]
        if state is not None:
            Path(d, 'in.bin').write_bytes(state)
            cmd.append(str(Path(d, 'in.bin')))
            if controller:
                Path(d, 'in2.bin').write_bytes(controller)
                cmd.append(str(Path(d, 'in2.bin')))
        try:
            subprocess.run(cmd, timeout=timeout, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError as e:  # for example an Intel plug-in on a Mac without Rosetta
            raise ProbeError(f'the helper could not be started ({e.strerror})') from None
        except subprocess.TimeoutExpired:
            raise ProbeError('the plug-in did not respond (it may be showing a licence window)') from None
        try:
            r = json.loads(Path(d, 'result.json').read_text('utf-8'))
        except (OSError, ValueError):
            raise ProbeError('the plug-in crashed while loading') from None
        if 'error' in r:
            raise ProbeError(r['error'])
        for part in ('processor', 'controller'):
            f = Path(d, part + '.bin')
            r[part] = f.read_bytes() if f.exists() else b''
        return r


def parse_json5(text):
    return json.loads(re.sub(r',(\s*[}\]])', r'\1', text))  # moduleinfo.json has trailing commas


def declared(compat, cid):
    out = set()
    for e in compat or []:
        if e.get('New', '').upper() == cid:
            out |= {o.upper() for o in e.get('Old', [])}
    return out


class Inventory:
    def __init__(self, log=lambda s: None):
        self.vst3, self.vst2_uids, self._classes, self.log = [], set(), {}, log
        self._live_database()
        self._disk()

    def _live_database(self):
        base = LIVE_DATABASE
        dbs = sorted(base.glob('Live-plugins-*.db'), key=lambda p: p.stat().st_mtime) if base.exists() else []
        if not dbs:
            return
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:  # copy: Live may be running
            for f in base.glob(dbs[-1].name + '*'):
                shutil.copy2(f, d)
            con = sqlite3.connect(Path(d, dbs[-1].name))
            try:
                rows = con.execute('select p.dev_identifier, p.name, p.vendor, m.path from plugins p '
                                   'join plugin_modules m using (module_id) where p.enabled').fetchall()
            except sqlite3.Error as e:
                self.log(f"Live's plug-in database could not be read ({e}); scanning folders instead.")
                rows = []
            finally:
                con.close()
        for dev, name, vendor, path in rows:
            if not Path(path).exists():
                continue
            if m := re.match(r'device:vst3:(\w+):([0-9a-f-]{36})', dev or ''):
                self.vst3.append(Vst3(m[2].replace('-', '').upper(), name, path, m[1] == 'instr', vendor or ''))
            elif m := re.match(r'device:vst:\w+:(-?\d+)', dev or ''):
                self.vst2_uids.add(int(m[1]) & 0xFFFFFFFF)

    def _disk(self):
        """Add plug-ins Live has not scanned yet, and what each plug-in declares it replaces."""
        known = {os.path.normcase(p.path) for p in self.vst3}
        for dirpath, dirs, files in (entry for root in VST3_FOLDERS for entry in os.walk(root)):
            for n in [x for x in dirs + files if x.lower().endswith('.vst3')]:
                p = Path(dirpath, n)
                if os.path.normcase(str(p)) not in known and binary_of(p).exists():
                    self._add(p)
            dirs[:] = [d for d in dirs if not d.lower().endswith('.vst3')]
        for p in self.vst3:
            info = self._moduleinfo(p.path)
            if info:
                p.replaces |= declared(info.get('Compatibility'), p.cid)

    @staticmethod
    def _moduleinfo(path):
        for f in (Path(path, 'Contents/Resources/moduleinfo.json'), Path(path, 'Contents/moduleinfo.json')):
            try:
                if f.exists():
                    return parse_json5(f.read_text('utf-8-sig'))
            except (OSError, ValueError):
                pass
        return None

    def _add(self, path):
        info = self._moduleinfo(path)
        try:
            classes = [(c['CID'], c['Category'], c['Name'], 'Instrument' in c.get('Sub Categories', []))
                       for c in info['Classes']] if info else \
                      [(c['cid'], c['category'], c['name'],
                        'Instrument' in c['subcategories'].split('|') if c.get('subcategories') else None)
                       for c in self.classes(path)['classes']]
        except (ProbeError, KeyError) as e:
            self.log(f'{path}: skipped, {e}')
            return
        for cid, category, name, instr in classes:
            if category == 'Audio Module Class':
                self.vst3.append(Vst3(cid.upper(), name, str(path), instr))

    def classes(self, path):
        if path not in self._classes:
            self._classes[path] = probe(path, 'classes')
        return self._classes[path]

    def is_missing(self, dev):
        if isinstance(dev, Vst3Device):
            return all(p.cid != dev.cid for p in self.vst3)
        if dev.uid in self.vst2_uids:
            return False
        # Live sometimes saves a bare file name, which says nothing about where the plug-in is.
        p = Path(dev.path)
        return not (p.is_absolute() and p.exists() and not intel_only(p))

    def find(self, dev):
        """-> (plugin, reason, certain) or (None, reason, False)"""
        if isinstance(dev, Vst3Device):  # a name proves nothing here: only a declared successor reads the old state
            self._ask_similar(dev)
            if hits := [p for p in self.vst3 if dev.cid in p.replaces]:
                return hits[0], 'it declares that it replaces this VST3', True
            return None, 'no installed VST3 declares that it replaces this one', False
        # Certain: the plug-in itself says so, by class ID or by declaration.
        prefix = '565354' + f'{dev.uid:08X}'  # 'VST' + VST2 ID (+ start of the name)
        if hits := [p for p in self.vst3 if p.cid.startswith(prefix)]:
            return hits[0], "its VST3 ID is derived from this plug-in's VST2 ID", True
        self._ask_similar(dev)
        if hits := [p for p in self.vst3 if any(o.startswith(prefix) for o in p.replaces)]:
            return hits[0], 'it declares that it replaces this VST2', True
        same_type = [p for p in self.vst3 if p.is_instrument in (None, dev.is_instrument)]
        if dev.uid and len(hits := [p for p in same_type if p.cid.endswith(f'{dev.uid:08X}')]) == 1:
            return hits[0], 'both formats carry the same plug-in code', True
        hits = [p for p in same_type if norm(p.name) == norm(dev.name)]
        if len({p.cid for p in hits}) == 1:
            return hits[0], 'same name', False
        if hits:
            return None, 'several installed VST3s have this name', False
        return None, 'no matching VST3 is installed', False

    def _ask_similar(self, dev):
        """Load only similarly named plug-ins to read their compatibility declaration."""
        a = norm(dev.name)
        for p in self.vst3:
            b = norm(p.name)
            if a and b and (a in b or b in a) and p.path not in self._classes:
                try:
                    p.replaces |= declared(parse_json5(self.classes(p.path)['compatibility'] or '[]'), p.cid)
                except (ProbeError, ValueError) as e:
                    self._classes[p.path] = {'classes': [], 'compatibility': None}
                    self.log(f'{p.name}: could not read its compatibility list ({e})')


def norm(name):
    """'Diva(x64)', 'Diva_x64' and 'Diva' are one plug-in; 'Pro-Q 2' and 'Pro-Q 3' are not."""
    n = re.sub(r'[\s_\-(\[]*(x64|x86_64|x86|64[ -]?bit|vst[23]?)[)\]]*(?=$|[\s_\-(\[])', '', name.strip(), flags=re.I)
    return re.sub(r'[^\w+]|_', '', n.casefold())
