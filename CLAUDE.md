# Plugin Migrator

Replaces missing VST2 plug-ins in Ableton Live Sets with installed VST3s. See docs/DEVELOPING.md for how it works.
README.md and all text in the app are for music producers who do not code: plain words, no jargon.

## Rules learned the hard way

- Never overwrite the user's set. Edit the XML as text so untouched devices stay byte-identical.
- VST3 parameter IDs are not VST2 indexes (Vital: 48, 49, ...). Always read them from the plug-in.
- `setState` returning OK does not mean the patch loaded. Vital 1.0.7 silently ignores patches from 1.6.4,
  and Live logs "Restored" anyway. Compare against the untouched plug-in.
- `setState` may also finish late: Massive XL returns OK and applies the patch 1-1.5 s later. The helper waits until the
  saved state changes and stands still (up to 5 s).
- Massive X is saved in the sets as a VST3, not a VST2. Massive XL declares its class ID as "Old", keeps its parameter
  IDs, and reads its state (format 1, XL writes 5: header, zlib, msgpack). 10 real patches compared equal on 2026-12-21
  except renamed enum entries and hashes.
- Plug-ins raise message boxes on bad state; the helper must hide and close them.
- `<Buffer>` is not always a patch: plug-ins without chunk support get Live's own list of floats.

## Platforms

- `probe/src/main.rs` is shared; `windows.rs` and `macos.rs` hold loading, the message/run loop and popup handling.
  Check the other platform with `cargo check --target <triple>`.
- Class IDs are in plain byte order on macOS and in COM order on Windows (`com()`).
- macOS: the helper is built for arm64 and x86_64, and `plugins.py` picks one per plug-in. Popups are caught by
  replacing AppKit methods (NSAlert, modal windows, window ordering), so nothing is shown.
- Live on Apple silicon does not register Intel-only plug-ins (Vital 1.0.7), so they are absent from its database.
- `VstPluginInfo/Path` may be a full path, a bare file name (`Diva.vst`) or absent. Only a full path is evidence.
- `build_win.ps1` makes `dist/*.zip` (x64 app, unsigned).
- `build_mac.sh` makes `dist/Plugin Migrator.app` and `dist/*.zip` (ad-hoc signed, not notarised). `./build_mac.sh intel` builds
  the Intel app, also on Apple silicon; it has only been run under Rosetta so far.

## Website

- `docs/` is served by GitHub Pages: `index.html`, `style.css`, `app.js`, `parse.js` (reads the set, in a worker). No build step.
- Keep `docs/google*.html`: it proves site ownership to Google Search Console.
- Keep copy minimal. Everything is self-hosted and the page's CSP blocks outside requests: sets must never leave the browser.
- A new release or tested plug-in must be updated in README.md, `index.html` and `TESTED`/`NEWER` in `app.js`.

## Open

- Confirmed in Live on macOS: Diva, Massive X to Massive XL, and six real projects (December 2026). Migrated sets have
  not yet been opened in Live on Windows.
- `tests/test set.als` is synthetic: placeholder patches, invented notes. Never commit a real set or a vendor's patches.

Audio Units are out of scope so far.
