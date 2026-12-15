# Changelog

## 1.1.0

- Check for stable GitHub releases at startup and from Tools. The single-file Windows build can download, verify and install an update after confirmation.
- Provide a permanent ZIP download link for future releases.
- Report backup cleanup issues separately after a successful slot replacement and refresh the open inventory.
- Discover additional Steam libraries in installed-game tests and run background file tests independently.

## 1.0.2

- Fix opening New Game Plus saves with a populated second inventory block. Edits preserve the second block byte for byte.
- Add Russian and English reference descriptions for sepith and notebook entries.
- Correct mixed-language text, typos and inconsistent item stat descriptions.
- Report missing descriptions and recover same-language text from the bundled or installed catalog.
- Ship a Windows ZIP containing a single executable.

## 1.0.1

- Use a single Heimdallr backdrop across the editor.
- Keep the catalog and inventory column headings readable in compact windows.
- Record only additions in the Recently added category.

## 1.0.0

- Browse the installed Cold Steel I Steam catalog, including fishing records and DLC listings.
- Edit inventory quantities with limits, undo and a pre-save change review.
- Save to a separate file or replace a slot with a timestamped backup. Windows overwrite protects the verified file against in-place writes and preserves a concurrently displaced version for recovery.
- Detect Steam library folders and the Windows Saved Games location. Skip incompatible slots and preserve inventory-independent data.
- Switch between English and Russian. A damaged optional translation pack leaves the original catalog available.
- Display local original game artwork where available, including fish, quartz variants and ARCUS covers.
- Ship a windowed Windows build with a versioned ZIP, SHA-256 checksum and third-party notices.
