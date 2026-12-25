"""Run: python -m unittest discover tests   (the end-to-end tests need Vital's VST3)"""
import gzip
import hashlib
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pluginmigrator import migrate as M  # noqa: E402
from pluginmigrator.als import LiveSet, value  # noqa: E402
from pluginmigrator.plugins import MAC, Inventory, Vst3, architectures, intel_only, norm, probe  # noqa: E402

SET = ROOT / 'tests/test set.als'  # four Divas, a BreadSlicer and a VST3, with made-up patches
VITAL = '56535456697461766974616C00000000'


METERS = Vst3('ABCDEF019182FAEB4A6C64726D6D7376', 'MiniMetersServer', 'm', False)  # the VST3 in the set


def inventory(*plugins):
    inv = Inventory.__new__(Inventory)
    inv.vst3, inv.vst2_uids, inv.log = list(plugins), set(), lambda s: None
    inv._classes = {p.path: {'classes': [], 'compatibility': None} for p in plugins}
    return inv


def chunk_of(state):
    """The VST2 chunk inside a VstW + FBCh state."""
    assert state[:4] == b'VstW' and b'FBCh' in state[:40]
    at = state.index(b'CcnK') + 156
    return state[at + 4:at + 4 + struct.unpack_from('>I', state, at)[0]]


def as_vst2(text, chunk, name, uid, params):
    """Turn the third Diva (it has automated filter cutoff) into another VST2."""
    m = list(re.finditer(r'<PluginDevice .*?</PluginDevice>', text, re.S))[3]
    x = m[0].replace('Diva(x64)', name).replace('1147754081', str(uid))
    x = re.sub(r'<Buffer>.*?</Buffer>', lambda _: f'<Buffer>{chunk.hex()}</Buffer>', x, flags=re.S)
    index, title = params
    x = x.replace('Value="VCF1: Frequency"', f'Value="{title}"').replace('<ParameterId Value="148"', f'<ParameterId Value="{index}"')
    return text[:m.start()] + x + text[m.end():]


class Units(unittest.TestCase):
    def test_names(self):
        for a, b in (('Diva(x64)', 'Diva'), ('Diva_x64', 'Diva'), ('Serum_x64', 'Serum'), ('Massive X', 'massive x')):
            self.assertEqual(norm(a), norm(b))
        for a, b in (('FabFilter Pro-Q 2', 'FabFilter Pro-Q 3'), ('Massive', 'Massive X'), ('TAL-U-NO-62', 'TAL-U-NO-LX')):
            self.assertNotEqual(norm(a), norm(b))

    def test_parameter_mapping(self):
        v3 = [{'id': 48, 'title': 'Cutoff'}, {'id': 49, 'title': 'Mix'}, {'id': 50, 'title': 'Mix'}, {'id': 9, 'title': 'Resonance'}]
        P = lambda n, i: type('P', (), {'name': n, 'id': i})()
        self.assertEqual(M.map_parameters([P('Cutoff', 0), P('Mix', 2), P('Resonanc', 3)], v3), {0: 48, 2: 50, 3: 9})
        self.assertEqual(M.map_parameters([P('Gone', 1)], v3), {1: None})

    def test_matching(self):
        d = LiveSet(SET).vst2[1]
        f = lambda *p: inventory(*p).find(d)
        by_name = Vst3('D' * 32, 'Diva', 'a', True)
        self.assertEqual(f(by_name)[0], by_name)
        self.assertFalse(f(by_name)[2])
        self.assertIsNone(f(Vst3('D' * 32, 'Diva', 'a', False))[0])  # an effect is no stand-in for an instrument
        old = Vst3('E' * 32, 'Renamed', 'b', True, replaces={'56535444695661646976612878363429'})
        self.assertEqual(f(by_name, old)[0], old)  # a declaration beats a name
        self.assertIsNone(f(Vst3('D' * 32, 'Diva', 'a', True), Vst3('C' * 32, 'Diva', 'b', True))[0])

    def test_parameter_dump_is_not_sent_as_a_patch(self):
        s = LiveSet(SET)
        self.assertEqual([round(v, 3) for v in M.parameter_dump(s.vst2[0])], [1, 1, 0.176])
        self.assertIsNone(M.parameter_dump(s.vst2[1]))


    def test_unknown_type_follows_the_vst2(self):
        def fake(path, mode, cid, state=None):
            return {'set_state': 0, 'dialogs': [], 'params': [], 'processor': b'x', 'controller': b''}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(M, 'probe', fake):
            p = Path(d, 's.als')
            p.write_bytes(SET.read_bytes())
            out = M.Migration(p, inventory(Vst3('0' * 32, 'Diva', 'x', None))).run()
            self.assertIn('Value="device:vst3:instr:', LiveSet(out).matches[1][0])

    def test_bare_file_name_is_not_a_location(self):
        d = LiveSet(SET).vst2[1]
        d.path = 'README.md'  # exists relative to the working directory, as "Diva.vst" might
        self.assertTrue(inventory().is_missing(d))

    @unittest.skipUnless(MAC, 'macOS bundles')
    def test_architectures(self):
        def bundle(root, name, head):
            b = Path(root, name, 'Contents/MacOS')
            b.mkdir(parents=True)
            (b / Path(name).stem).write_bytes(head)
            return b.parent.parent
        fat = struct.pack('>II', 0xCAFEBABE, 2) + struct.pack('>5I', 0x01000007, 3, 0, 0, 0) + struct.pack('>5I', 0x0100000C, 0, 0, 0, 0)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(architectures(bundle(d, 'A.vst3', fat)), {'x86_64', 'arm64'})
            self.assertEqual(architectures(bundle(d, 'B.vst3', struct.pack('<II', 0xFEEDFACF, 0x01000007))), {'x86_64'})
            self.assertEqual(architectures(Path(d, 'missing.vst3')), set())


class Diva(unittest.TestCase):
    """A set with a stand-in for Diva's VST3."""
    def test_rewrites_only_the_divas(self):
        titles = [{'id': 1000 + i, 'title': f'p{i}', 'value': 0.0, 'flags': 1} for i in range(281)]
        titles[148] = {'id': 5148, 'title': 'VCF1: Frequency', 'value': 0.0, 'flags': 1}

        def fake(path, mode, cid, state=None):
            ps = [dict(p, value=0.5) for p in titles] if state and b'#pgm' in state else titles
            return {'set_state': 0, 'dialogs': [], 'params': ps, 'processor': b'OUT' + (state or b''), 'controller': b''}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(M, 'probe', fake):
            p = Path(d, 's.als')
            p.write_bytes(SET.read_bytes())
            m = M.Migration(p, inventory(METERS, Vst3('0123456789ABCDEFFEDCBA9876543210', 'Diva', 'x', True)))
            out = m.run()
            self.assertEqual([i.status for i in m.items], [M.SKIPPED] + [M.VERIFIED] * 4)
            self.assertEqual(p.read_bytes(), SET.read_bytes())
            a, b = m.set, LiveSet(out)
            gap = lambda s: re.sub(r'<PluginDevice .*?</PluginDevice>', '#', s.text, flags=re.S)
            self.assertEqual(gap(a), gap(b))
            self.assertEqual(a.matches[0][0], b.matches[0][0])  # BreadSlicer untouched
            ids = lambda s: re.findall(r'<(?:Automation|Modulation)Target Id="\d+"', s.text)
            self.assertEqual(ids(a), ids(b))
            self.assertIn('<ParameterId Value="5148"', b.matches[3][0])
            self.assertNotEqual(m.output_path(), out)  # a second run gets a new name


class Successor(unittest.TestCase):
    """A missing VST3 replaced by the VST3 that declares it supersedes it, as Massive XL does for Massive X."""
    OLD, NEW = '5653544E6924486D6173736976652078', '81866FA9E7AD4783861A764DDAC18F9B'

    def migrate(self, d, *plugins, changed=True):
        def first(path, mode, cid, state=None, **_):
            return {'set_state': 0, 'dialogs': [], 'params': [{'id': i, 'title': f'p{i}', 'value': 0.0, 'flags': 1} for i in range(281)],
                    'processor': b'MX' + (state or b''), 'controller': b'ctl'}

        def second(path, mode, cid, state=None, controller=None):
            self.assertIn(controller, (None, b'ctl'))
            ps = [{'id': i, 'title': 'renamed', 'value': 0.5 if state and changed else 0.0, 'flags': 1} for i in range(200)]
            return {'set_state': 0, 'dialogs': [], 'params': ps, 'processor': b'XL' if state and changed else b'', 'controller': b''}
        p = Path(d, 's.als')
        p.write_bytes(SET.read_bytes())
        with mock.patch.object(M, 'probe', first):
            old = M.Migration(p, inventory(METERS, Vst3(self.OLD, 'Massive X', 'x', True, replaces={'56535444695661' + '0' * 18}))).run()
        with mock.patch.object(M, 'probe', second):
            m = M.Migration(old, inventory(METERS, *plugins))
            return m, m.run()

    def test_declared_successor(self):
        with tempfile.TemporaryDirectory() as d:
            m, out = self.migrate(d, Vst3(self.NEW, 'Massive XL', 'y', True, replaces={self.OLD}))
            self.assertEqual([i.status for i in m.items], [M.SKIPPED] + [M.VERIFIED] * 4)
            a, b = m.set, LiveSet(out)
            self.assertEqual({(v.name, v.cid, v.processor, v.controller) for v in b.vst3[:4]}, {('Massive XL', self.NEW, b'XL', b'')})
            gap = lambda s: re.sub(r'<PluginDevice .*?</PluginDevice>', '#', s.text, flags=re.S)
            self.assertEqual(gap(a), gap(b))
            for x, y in zip(a.vst3[:4], b.vst3):  # IDs survive although every title changed
                self.assertEqual([p.id for p in x.params if p.id < 200], [p.id for p in y.params])
            self.assertNotIn(self.OLD[:8].lower() + '-', b.matches[1][0])

    def test_unchanged_patch_is_flagged_and_kept(self):
        with tempfile.TemporaryDirectory() as d:
            m, out = self.migrate(d, Vst3(self.NEW, 'Massive XL', 'y', True, replaces={self.OLD}), changed=False)
            self.assertEqual({i.status for i in m.items[1:]}, {M.UNCONFIRMED})
            self.assertEqual([(v.processor, v.controller) for v in LiveSet(out).vst3[:4]],
                             [(v.processor, b'ctl') for v in m.set.vst3[:4]])

    def test_similar_name_is_not_enough_and_installed_is_left_alone(self):
        with tempfile.TemporaryDirectory() as d:
            m, out = self.migrate(d, Vst3(self.NEW, 'Massive X', 'y', True))
            self.assertIsNone(out)
            self.assertEqual({i.status for i in m.items}, {M.SKIPPED})
        with tempfile.TemporaryDirectory() as d:
            m, out = self.migrate(d, Vst3(self.OLD, 'Massive X', 'y', True))
            self.assertEqual(len(m.items), 1)  # only BreadSlicer


class Vital(unittest.TestCase):
    def test_patch_survives(self):
        inv = Inventory()
        v = next((p for p in inv.vst3 if p.cid == VITAL), None)
        if not v:
            self.skipTest('Vital VST3 not installed')
        clean = probe(v.path, 'load', VITAL)
        chunk = chunk_of(clean['processor'])
        self.assertIn(b'"chorus_dry_wet":0.5', chunk)
        now, base = self.check(inv, chunk.replace(b'"chorus_dry_wet":0.5', b'"chorus_dry_wet":0.9'), clean)
        self.assertEqual([round(now[k], 3) for k in now if now[k] != base[k]], [0.9])

    def test_patch_from_a_newer_version_is_kept_and_flagged(self):
        inv = Inventory()
        v = next((p for p in inv.vst3 if p.cid == VITAL), None)
        if not v:
            self.skipTest('Vital VST3 not installed')
        clean = probe(v.path, 'load', VITAL)
        chunk = re.sub(rb'"synth_version":"[^"]*"', b'"synth_version":"99.0.0"', chunk_of(clean['processor']))
        chunk = chunk.replace(b'"chorus_dry_wet":0.5', b'"chorus_dry_wet":0.9')
        self.check(inv, chunk, clean, M.UNCONFIRMED)
        self.assertEqual(chunk_of(self.saved), chunk)

    def check(self, inv, chunk, clean, status=M.VERIFIED):
        p4 = clean['params'][4]
        with tempfile.TemporaryDirectory() as d:
            src = Path(d, 'vital.als')
            text = as_vst2(LiveSet(SET).text, chunk, 'Vital(x64)', int.from_bytes(b'Vita', 'big'), (4, p4['title']))
            src.write_bytes(gzip.compress(text.encode()))
            before = hashlib.sha256(src.read_bytes()).digest()
            m = M.Migration(src, inv)
            out = m.run()
            item = next(i for i in m.items if i.dev.name == 'Vital(x64)')
            self.assertEqual((item.status, item.certain, bool(item.notes)), (status, True, status != M.VERIFIED or intel_only(item.plugin.path)))
            self.assertEqual(hashlib.sha256(src.read_bytes()).digest(), before)
            x = LiveSet(out).matches[3][0]
            self.assertEqual(value(x, 'BranchDeviceId'), 'device:vst3:instr:56535456-6974-6176-6974-616c00000000')
            self.assertIn(f'<ParameterId Value="{p4["id"]}"', x)
            saved = self.saved = bytes.fromhex(''.join(re.search(r'<ProcessorState>(.*?)</', x, re.S)[1].split()))
            now = {p['id']: p['value'] for p in probe(inv.find(item.dev)[0].path, 'load', VITAL, state=saved)['params']}
            return now, {p['id']: p['value'] for p in clean['params']}


    def test_rejection_is_caught_silently(self):
        """Vital answers a corrupt patch with a message box; it must be closed and reported."""
        v = next((p for p in Inventory().vst3 if p.cid == VITAL), None)
        if not v:
            self.skipTest('Vital VST3 not installed')
        r = probe(v.path, 'load', VITAL, state=b'\x7fnot a preset\x00' * 8, timeout=20)
        self.assertIn('corrupted', ' '.join(r['dialogs']))


if __name__ == '__main__':
    unittest.main()
