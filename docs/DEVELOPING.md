# For developers

## How it works

1. `als.py` unzips the set and finds VST2 devices whose plug-in is neither in Live's plug-in database nor on disk,
   and VST3 devices whose class ID is not installed.
2. `plugins.py` picks the successor: VST3 ID derived from the VST2 ID, then the plug-in's own compatibility
   declaration, then a shared plug-in code, then the same name. For a missing VST3 only the declaration counts.
3. `probe/` (Rust) loads the VST3 in a separate hidden process, feeds it the old patch and returns the
   state the plug-in itself saves, plus its parameter list.
4. `migrate.py` maps automated parameters to the VST3's IDs by name and writes the new set.

Live's API (LOM) cannot swap plug-ins or set their state, so this edits the file, not an open set. On Apple silicon,
Intel-only VST3s are migrated through Rosetta, but Live shows them only when it runs under Rosetta too.

## Run and build

With Python 3.10+ and the helper built (`cd probe`, then `cargo win` or `cargo mac`):

    python -m pluginmigrator "song.als"            # report only
    python -m pluginmigrator "song.als" --migrate
    python -m unittest discover tests

`build_win.ps1` and `build_mac.sh` build the apps into `dist/`. Both need Rust and uv.
