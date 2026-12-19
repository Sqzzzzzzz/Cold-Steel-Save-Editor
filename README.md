# Cold Steel I Inventory Editor

[![Windows build](https://github.com/Sqzzzzzzz/Cold-Steel-Save-Editor/actions/workflows/windows.yml/badge.svg)](https://github.com/Sqzzzzzzz/Cold-Steel-Save-Editor/actions/workflows/windows.yml)
[![Latest release](https://img.shields.io/github/v/release/Sqzzzzzzz/Cold-Steel-Save-Editor)](https://github.com/Sqzzzzzzz/Cold-Steel-Save-Editor/releases/latest)
[![MIT license](https://img.shields.io/badge/code-MIT-blue)](LICENSE)

A Windows inventory editor for **The Legend of Heroes: Trails of Cold Steel I** on PC (Steam). Browse the installed game's catalog, review edits before writing, and keep a byte-for-byte backup of the original slot.

![English item catalog showing healing items and EP charges](docs/editor.png)

![Russian item catalog showing the fishing journal](docs/editor-ru.png)

*Both screenshots show the interface on the main branch with the editor's in-memory demo inventory.*

## Features

- Search by name, ID or description. Filter by category, ownership and source, and sort the catalog or inventory.
- Add items, change quantities, remove items and apply supported changes to multiple selections. Review, undo or reset edits before saving.
- Open the most recent compatible save, compare inventory counts between two saves, and export the inventory to CSV.
- Save a separate copy or overwrite the current slot with a timestamped backup.
- Switch the interface, item names and descriptions between English and Russian.
- Browse fishing records and DLC listings from the game's tables. Entries such as fishing journal records, DLC packs and equipped master quartz have editing restrictions.

## Requirements and installation

- 64-bit Windows 10 (version 1809 or later) or Windows 11, following the [Qt 6.11 platform requirements](https://doc.qt.io/qt-6.11/supported-platforms.html#desktop-platforms). The Windows build includes Python and Qt.
- The Steam PC installation of **Trails of Cold Steel I**, with its item table at `data/text/dat_us/t_item.tbl`.
- A version-8 XSEED PC save (460,992 bytes) for inventory editing. Other games, console saves and other PC editions are outside the verified scope.

Download the Windows x64 ZIP from the [latest stable release](https://github.com/Sqzzzzzzz/Cold-Steel-Save-Editor/releases/latest). Extract `Cold_Steel_I_Inventory_Editor.exe` into a writable folder and run it. To verify the archive, compare `Get-FileHash -Algorithm SHA256 <archive.zip>` with the [SHA-256 checksum](https://github.com/Sqzzzzzzz/Cold-Steel-Save-Editor/releases/latest/download/SHA256SUMS.txt).

The EXE includes the theme, original game artwork and bilingual item text. The editor reads item IDs and limits from your Steam installation.

### Updates

Starting with v1.1.0, the single-file editor checks GitHub Releases in the background at startup. Review the release notes in your selected language, then choose **Update and restart** to download and verify the release, replace the EXE in its current folder and reopen the editor. Finish pending edits first. You can turn off startup checks or choose **Check for updates** under **Tools → Settings**. Offline startup works normally.

Users of v1.0.2 and earlier need to download the new editor once. Source and folder builds offer the release page for manual updates. If Windows PowerShell is unavailable or the folder is read-only, extract the latest ZIP into a writable folder.

Share the [latest release page](https://github.com/Sqzzzzzzz/Cold-Steel-Save-Editor/releases/latest) in posts. Releases from v1.1.0 also include a [permanent direct ZIP link](https://github.com/Sqzzzzzzz/Cold-Steel-Save-Editor/releases/latest/download/Cold-Steel-I-Inventory-Editor-windows-x64-onefile.zip). Both ZIP names contain the same bytes and use the same SHA-256 checksum.

## Using the editor

1. Start the editor. If Steam detection does not find the game, use **Tools → Scan game folder** and select the directory containing `ed8.exe`.
2. Use **Latest save** (F5) or **Open manually** (Ctrl+O). The latest-save search uses the Windows Saved Games folder under `Falcom\ed8`, or the last folder you opened. It checks slot names such as `save019.dat` and `autosave00.dat`, skipping incompatible files.
3. In **Item catalog** or **My inventory**, select a row. Enter the desired quantity and choose **Apply quantity**. You can remove an item with **Delete from save**. These actions edit the in-memory inventory.
4. Open **Review changes** to confirm the changes. Use **Save a copy** (Ctrl+S) to create a new `.dat`, or **Save with backup** to update the open slot. Close the game before overwriting a slot.
5. Use the language selector in the top bar to switch between English and Russian.

### Backups and recovery

**Save with backup** checks whether the slot has changed since opening, creates `<slot>.<timestamp>.bak` beside the slot and writes the edited inventory. After a successful Windows replacement, the editor reports a warning if it detects a competing version or cannot verify or remove the additional `.displaced.bak` recovery file. The warning shows the recovery path.

To restore a backup, open its `.bak` file with **Open manually** and use **Save a copy** to write it as a new `.dat`. To use the restored copy in the game, close the game, keep a separate copy of the target slot, then replace that existing slot file with the restored copy. An exported file does not create a new entry in the game's slot index.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Game directory not found | Choose the installation containing `ed8.exe` and `data/text/dat_us/t_item.tbl`. The editor also looks in additional libraries registered by Steam. |
| No compatible save found | Open a version-8 Steam slot manually. Files such as `sdslot.dat`, thumbnails and autosave sidecars are separate from the save slot. |
| Source changed or write access denied | Close the game, allow Steam Cloud to finish, and reopen the slot. You can also save a separate copy to a writable folder. |
| Item names are placeholders | In **Tools → Scan game folder**, select the Steam game directory and check that the catalog loads. |
| Game artwork is missing | Download the release ZIP again and run the extracted EXE. For the folder-based build, keep `_internal` next to the EXE. |

## Known limitations

- Editing is limited to the inventory block. The editor leaves progression, sepith balances, equipped master quartz, slot indexes and thumbnails alone.
- Structural validation covers the save header, file size and inventory records. It does not validate every field in the game state.
- DLC listings reflect the installed tables. The editor does not change Steam ownership or unlock packages.
- Some items share their native inventory icon.
- Windows builds are unsigned.

## Local artwork and item text

The complete theme is embedded in the single-file EXE. It loads from `_internal/assets` in the folder-based build and from `assets` when running from source. The backdrop uses a [Heimdallr image from Nihon Falcom](https://www.falcom.co.jp/sen/world/show/ss39_l.jpg). The bilingual catalog, `assets/item-text.json`, is a UTF-8 object with `en` and `ru` maps. Each map uses decimal item IDs or references such as `fish:0` and `dlc:25` as keys, with `[name, description]` as values.

To extract the supported menu and inventory art from your own installation for local use, run:

```powershell
python game_art.py "C:\Program Files (x86)\Steam\steamapps\common\Trails of Cold Steel" "C:\Tools\SenPatcher.exe"
```

The importer handles the menu, standard items, master quartz, game logo and Blade cards. The release asset list is in [build_preview.py](build_preview.py). The Russian item text is credited to [Zeru and the Sen no Kiseki translation project](https://steamcommunity.com/sharedfiles/filedetails/?id=2169950170).

## Build and test

Use 64-bit Python 3.14 on Windows.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe build_preview.py --onefile
.\.venv\Scripts\python.exe package_release.py --onefile
.\.venv\Scripts\python.exe verify_package.py release/onefile --onefile --full-theme
```

The single-file build extracts its runtime files to a temporary directory at startup. For a folder-based build, omit `--onefile` from the three commands and verify the ZIP in `release/local`.

Installed-game UI tests use the same Steam library discovery as the editor. GUI tests for background file operations use synthetic data and run without the game. The Windows workflow also starts the packaged executable with and without a synthetic save.

To check an asset-free build, pass `--without-assets` to both build and packaging commands. Run the verifier without `--full-theme` on `release/onefile-portable` (single EXE) or `release/portable` (folder build). Both variants must load the test inventory without bundled artwork or translations.

For each release, update `version.py` and the English and Russian sections of [the release notes](docs/release-notes.md). Keep the headings `## What's new`, `## Что нового` and `## Installation` so the editor can display the appropriate text. The Windows workflow uses these notes for the draft GitHub release. Update checks use the latest published stable release.

## License and credits

The editor code is distributed under the [MIT license](LICENSE). It builds on the [Cold Steel IV](https://github.com/Sqzzzzzzz/Cold-Steel-IV-Save-Editor) interface and earlier [Cold Steel III](https://github.com/Sqzzzzzzz/Cold-Steel-3-Inventory-Editor-RU-ENG-) editor work. Game artwork, text and trademarks belong to their respective owners. This is a fan project unaffiliated with Nihon Falcom, XSEED Games and Valve. See [third-party notices](third_party/README.md) for the runtime libraries.
