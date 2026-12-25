import argparse
import sys

from .migrate import PRESENT, Migration


def main():
    ap = argparse.ArgumentParser(prog='pluginmigrator', description='Swap missing VST2 plug-ins in a Live Set for '
                                 'their installed VST3 versions. The original file is never changed. '
                                 'Without arguments, opens the window.')
    ap.add_argument('set', nargs='?', help='.als file')
    ap.add_argument('--migrate', action='store_true', help='write "<name> (VST3).als"; otherwise only report')
    a = ap.parse_args()
    if not a.set or (sys.stdout is None and not a.migrate):  # no console: a set was dropped on the app
        from .app import main as gui
        return gui(a.set)
    try:
        m = Migration(a.set, log=lambda s: print('  !', s))
        print(f'{a.set}  ({m.set.creator})')
        out = m.run() if a.migrate else None
    except (OSError, ValueError, RuntimeError) as e:
        sys.exit(f'Error: {e}')
    for i in m.items:
        state = i.status if a.migrate or i.status == PRESENT else 'can migrate' if i.plugin else 'cannot migrate'
        target = f' -> {i.plugin.name}' if i.plugin else ''
        print(f'  [{state}] {i.dev.track}: {i.dev.name}{target} ({i.reason})')
        for n in i.notes:
            print('      -', n)
    if a.migrate:
        print(f'Saved {out}' if out else 'Nothing was migrated; no file written.')


main()
