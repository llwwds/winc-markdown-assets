# Markdown Assets Sync

A minimal declarative Winc plugin for managing companion image/asset folders alongside Markdown notes (designed to pair with Winc's built-in `markdown.imageFolder: "assets/${filename}"`).

## Features

- **Rename Markdown (Sync Assets & Links)**: Renames the `.md` file, renames its companion asset folder (e.g. `assets/<old>` -> `assets/<new>`), and rewrites relative image/attachment links inside the document (supports standard Markdown links, angle-bracketed paths, URL-encoded paths, Obsidian relative `![[...]]` Wikilinks, and `<img src="...">` while skipping code blocks and inline code).
- **Move Markdown (Sync Assets)**: Moves the `.md` file together with its companion `assets/<filename>` folder to a destination directory, keeping relative asset links valid without broken paths, and optionally prunes empty intermediate parent directories (such as an empty `assets/` folder).

## Requirements

- Winc `>= 0.3.798` with the **Plugins** module enabled (`Settings → Modules`).
- `python3` (Python 3.9+ standard library only; no third-party packages required).

## Recommended Winc Settings

Configure Winc's `Settings → Markdown → Pasted Images` (or `config.json`) to match this plugin's `assetFolderTemplate` setting:

```json
"markdown": {
  "imageFolder": "assets/${filename}",
  "imageName": "file-${date}"
}
```

## Notes

- Because Winc v1 declarative plugins do not intercept native file-tree rename/drag events, invoke these commands from the **File Tree / Tab / Editor context menu** or the **Command Palette**.
- The script refuses to overwrite existing files or conflicting destination asset folders.
