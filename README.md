# Plugin Migrator

**Open old Ableton projects without losing your sounds.** Plugin Migrator finds the missing VST2 plug-ins in a Live set and
swaps them for the VST3 versions you have installed, bringing your patches and automation across where the plug-in
allows it.

### [Check your set in the browser](https://thinkinsound.github.io/plugin-migrator/)

### [⬇ Download for Windows](https://github.com/ThinkInSound/plugin-migrator/releases/download/v0.1.0-beta/Plugin-Migrator-0.1.0-beta-windows-x64.zip)

### [⬇ Download for Mac, Apple silicon (M1 or newer)](https://github.com/ThinkInSound/plugin-migrator/releases/download/v0.1.0-beta/Plugin-Migrator-0.1.0-beta-macos-arm64.zip)

### [⬇ Download for Mac, Intel](https://github.com/ThinkInSound/plugin-migrator/releases/download/v0.1.0-beta/Plugin-Migrator-0.1.0-beta-macos-intel.zip)

Free beta, no coding or Python needed. Not sure which Mac you have? Look under *Apple menu > About This Mac*.
Apple silicon needs macOS 11 or later, Intel needs macOS 10.15 or later. The Intel app has not been tried on a real Intel Mac yet.

![Plugin Migrator after converting a set: four plug-ins replaced with their patches, one not replaced because its VST3 is not installed](docs/screenshot.png)

## Your original project is safe

Plugin Migrator doesn't change your original set. It saves a new copy next to it; `My Song.als` stays as it is, and you get
`My Song (VST3).als`.

## How to use it

1. **Install the VST3 versions** of the plug-ins your project uses.
2. **Download and unzip** Plugin Migrator.
3. Click **Open Live Set…** and choose your project's `.als` file.
4. Click **Migrate**.
5. Open the new **(VST3)** set in Live.

**Windows may show a blue "Windows protected your PC" box** the first time. That is because this free app is not signed
with a paid certificate. If you downloaded it from this page, click *More info*, then *Run anyway*.

**Your Mac will say it cannot check the app** the first time, for the same reason. If you downloaded it from this page, close the
message, go to *System Settings* (*System Preferences* on older Macs) *> Privacy & Security*, scroll down and click *Open Anyway*.

## What the results mean

| It says | What to do |
|---|---|
| **Patch loaded** | The new plug-in took your old sound. Give it a quick listen. |
| **Check this one by ear** | The patch was copied, but the app could not confirm that it loaded. If it sounds wrong, update the plug-in and open the new set again. |
| **Replaced, but the patch was lost** | The new plug-in is in place with its default sound. Your automation is kept where the knobs could be matched. |
| **Not migrated** | The VST3 is not installed or would not load. Install it and try again. |

Click any row for more detail. If the app misses a plug-in you do have, click its row and pick it under
**Replace selected with**.

## Which plug-ins work?

| Plug-in | Status |
|---|---|
| Diva | Works, checked in Live on a Mac |
| Massive X to Massive XL | Works, checked in Live on a Mac |
| Vital | Patches carry over on Windows, not yet checked on Mac |

Any VST should work, but others have not been checked. Six real projects have been converted so far, on a Mac. The Windows app is
newer, so your feedback helps a lot.

**[Tell me how your plug-in did](https://github.com/ThinkInSound/plugin-migrator/issues/new?template=plugin-report.yml)**
(you need a free GitHub account).

## Good to know

- Listen through the new set before you rely on it. Some plug-ins cannot read their old patches.
- If you still have the old plug-in on another computer, save your most important patches as presets there first.
- It does not convert Audio Units, 32-bit plug-ins, or saved racks and presets (`.adg`, `.adv`).
- Nothing is uploaded. The app works entirely on your computer.

---

Free software under the [GNU AGPL v3](LICENSE), without any warranty. Copyright (C) 2026 ThinkInSound. For developers:
[how it works and how to build it](docs/DEVELOPING.md).

Unofficial: not affiliated with or endorsed by Ableton, Steinberg or any plug-in maker. Ableton and Live are trademarks of
Ableton AG. VST is a trademark of Steinberg Media Technologies GmbH. Other names belong to their owners.
