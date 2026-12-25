# Plugin Migrator for Ableton Live sets (unofficial, beta)

Replaces missing VST2 plug-ins in an Ableton Live Set with their installed VST3 versions, keeping
patches, automation and track layout where the VST3 allows it. Runs on Windows and macOS.

**Your original set is never changed.** The result is saved as `<name> (VST3).als` next to it. Not every patch can be
carried over: check the status of each plug-in, and listen to the new set before you rely on it.

## Use

1. Install the VST3 versions of your plug-ins first.
2. Start the app:
   - **Windows:** unzip the download and open `Plugin Migrator.exe`. It is not signed, so Windows may warn you:
     choose *More info*, then *Run anyway*.
   - **macOS:** build `Plugin Migrator.app` with `./build_mac.sh`; it appears in `dist/`.
3. Open a set (on Windows you can also drop it on the app) and press **Migrate**. If a VST3 is not offered, select the
   device and pick it from the list.

From the source, with Python 3.10+ and the helper built (see below):

    python -m pluginmigrator "song.als"            # report only
    python -m pluginmigrator "song.als" --migrate

Missing VST3s are replaced too when an installed VST3 declares itself the successor, for example Massive X by
Massive XL.

## Tested so far

| Plug-in | Result |
|---|---|
| Diva (VST2 to VST3) | Works, opened in Live on macOS |
| Massive X to Massive XL | Works, opened in Live on macOS |
| Vital (VST2 to VST3) | Patch carried over in automated tests on Windows; not yet checked in Live |

Six real projects have been converted on macOS. Migrated sets have not yet been opened in Live on Windows. Reports about
other plug-ins are welcome: please open an issue with the plug-in's name and version, and the status shown.

## What the results mean

| Status | Meaning |
|---|---|
| patch loaded | The VST3 took the old patch and its sound settings changed accordingly |
| patch copied, not confirmed | Nothing visibly changed: default sound, or the VST3 is older than the patch. Patch data is kept |
| plug-in swapped, patch lost | The VST3 rejected the patch; it starts from its default |
| not migrated | No VST3 found, or it would not load. The device is left as it was |

## How it works

1. `als.py` unzips the set and finds VST2 devices whose plug-in is neither in Live's plug-in database nor on disk,
   and VST3 devices whose class ID is not installed.
2. `plugins.py` picks the successor: VST3 ID derived from the VST2 ID, then the plug-in's own compatibility
   declaration, then a shared plug-in code, then the same name. For a missing VST3 only the declaration counts.
3. `probe/` (Rust) loads the VST3 in a separate hidden process, feeds it the old patch and returns the
   state the plug-in itself saves, plus its parameter list.
4. `migrate.py` maps automated parameters to the VST3's IDs by name and writes the new set.

Build the helper with `cd probe`, then `cargo win` or `cargo mac`. Run the tests with `python -m unittest discover tests`.
Build the app with `build_win.ps1` or `build_mac.sh` (both need Rust and uv).

## Limits

- Live's API (LOM) cannot swap plug-ins or set their state, so this edits the file, not an open set.
- On Apple silicon, Intel-only VST3s are migrated through Rosetta, but Live shows them only when it runs under
  Rosetta too. The result says so.
- Not covered: Audio Units, 32-bit VST3s, and `.adg`/`.adv` presets.

## Licence

Copyright (C) 2026 ThinkInSound. Free software under the GNU Affero General Public License, version 3 only; see
[LICENSE](LICENSE). It comes with no warranty.

Not affiliated with or endorsed by Ableton, Steinberg or any plug-in maker. Ableton and Live are trademarks of Ableton AG;
VST is a trademark of Steinberg Media Technologies GmbH. Other names belong to their owners.
