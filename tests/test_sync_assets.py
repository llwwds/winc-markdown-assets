from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = (
    Path(__file__).resolve().parents[1]
    / "plugins"
    / "markdown-assets"
    / "scripts"
    / "sync_assets.py"
)

spec = importlib.util.spec_from_file_location("sync_assets", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
sync_assets = importlib.util.module_from_spec(spec)
sys.modules["sync_assets"] = sync_assets
spec.loader.exec_module(sync_assets)


class RewriteLinksTests(unittest.TestCase):
    def test_standard_markdown_wikilink_html_and_ref_links(self) -> None:
        src = "\n".join(
            [
                "# 标题",
                "![图1](assets/旧笔记/file-1.png)",
                "![图2](./assets/旧笔记/sub/file-2.png \"说明\")",
                "![编码](assets/%E6%97%A7%E7%AC%94%E8%AE%B0/a%20b.png?v=1#top)",
                "![带括号](assets/旧笔记/img(1).png)",
                "[![嵌套图](assets/旧笔记/nested.png)](assets/旧笔记/full.png)",
                "![[assets/旧笔记/wiki.png|400]]",
                "[[assets/旧笔记/doc.pdf#page=2|附件]]",
                '<img src="assets/旧笔记/html.png" alt="h">',
                "[ref-img]: assets/旧笔记/ref.png",
                "![不误伤前缀](assets/旧笔记2/other.png)",
                "![远端图](https://example.com/assets/旧笔记/remote.png)",
                "![绝对路径](/assets/旧笔记/abs.png)",
            ]
        )
        out, count = sync_assets.rewrite_markdown_links(src, "assets/旧笔记", "assets/新笔记")
        self.assertEqual(count, 10)
        self.assertIn("![图1](assets/新笔记/file-1.png)", out)
        self.assertIn("![图2](./assets/新笔记/sub/file-2.png \"说明\")", out)
        self.assertIn("![编码](assets/%E6%96%B0%E7%AC%94%E8%AE%B0/a%20b.png?v=1#top)", out)
        self.assertIn("![带括号](assets/新笔记/img(1).png)", out)
        self.assertIn("[![嵌套图](assets/新笔记/nested.png)](assets/新笔记/full.png)", out)
        self.assertIn("![[assets/新笔记/wiki.png|400]]", out)
        self.assertIn("[[assets/新笔记/doc.pdf#page=2|附件]]", out)
        self.assertIn('<img src="assets/新笔记/html.png" alt="h">', out)
        self.assertIn("[ref-img]: assets/新笔记/ref.png", out)
        # Untouched links
        self.assertIn("![不误伤前缀](assets/旧笔记2/other.png)", out)
        self.assertIn("![远端图](https://example.com/assets/旧笔记/remote.png)", out)
        self.assertIn("![绝对路径](/assets/旧笔记/abs.png)", out)

    def test_skips_fenced_and_inline_code(self) -> None:
        src = "\n".join(
            [
                "行内代码 `![code](assets/old/a.png)` 不该改。",
                "```markdown",
                "![fence](assets/old/b.png)",
                "![[assets/old/c.png]]",
                "```",
                "~~~",
                '<img src="assets/old/d.png">',
                "~~~",
                "正文 ![real](assets/old/e.png)",
            ]
        )
        out, count = sync_assets.rewrite_markdown_links(src, "assets/old", "assets/new")
        self.assertEqual(count, 1)
        self.assertIn("`![code](assets/old/a.png)`", out)
        self.assertIn("![fence](assets/old/b.png)", out)
        self.assertIn("![[assets/old/c.png]]", out)
        self.assertIn('<img src="assets/old/d.png">', out)
        self.assertIn("正文 ![real](assets/new/e.png)", out)

    def test_auto_wraps_angle_brackets_when_new_name_has_spaces(self) -> None:
        src = (
            "![pic](assets/old/a.png)\n"
            "![pic2](<assets/old name/b.png>)\n"
            "![legacy](assets/old/img (1).png)\n"
        )
        out, count = sync_assets.rewrite_markdown_links(src, "assets/old", "assets/new name")
        self.assertEqual(count, 2)
        self.assertIn("![pic](<assets/new name/a.png>)", out)
        self.assertIn("![pic2](<assets/old name/b.png>)", out)
        self.assertIn("![legacy](<assets/new name/img (1).png>)", out)

    def test_rewrites_legacy_unbracketed_space_folder_name(self) -> None:
        src = '![legacy](assets/old note/pic 1.png) ![with-title](assets/old note/pic.png "my title")\n'
        out, count = sync_assets.rewrite_markdown_links(src, "assets/old note", "assets/new note")
        self.assertEqual(count, 2)
        self.assertIn("![legacy](<assets/new note/pic 1.png>)", out)
        self.assertIn('![with-title](<assets/new note/pic.png> "my title")', out)


class FileOperationsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_rename_syncs_md_assets_and_links(self) -> None:
        md = self.root / "笔记A.md"
        asset_dir = self.root / "assets" / "笔记A"
        asset_dir.mkdir(parents=True)
        (asset_dir / "file-1.png").write_bytes(b"PNG")
        md.write_text("# 笔记\n\n![img](assets/笔记A/file-1.png)\n", encoding="utf-8")

        msg = sync_assets.cmd_rename(md, "笔记B", "assets/${filename}", prune_empty=True)
        new_md = self.root / "笔记B.md"
        new_asset_dir = self.root / "assets" / "笔记B"

        self.assertIn("笔记A.md -> 笔记B.md", msg)
        self.assertFalse(md.exists())
        self.assertTrue(new_md.is_file())
        self.assertFalse(asset_dir.exists())
        self.assertTrue((new_asset_dir / "file-1.png").is_file())
        self.assertEqual(
            new_md.read_text(encoding="utf-8"),
            "# 笔记\n\n![img](assets/笔记B/file-1.png)\n",
        )

    def test_rename_preserves_dots_in_name_and_handles_explicit_ext(self) -> None:
        md = self.root / "draft.md"
        md.write_text("hello", encoding="utf-8")

        sync_assets.cmd_rename(md, "v1.2 总结", "assets/${filename}", prune_empty=True)
        v12 = self.root / "v1.2 总结.md"
        self.assertTrue(v12.is_file())

        sync_assets.cmd_rename(v12, "final.md", "assets/${filename}", prune_empty=True)
        self.assertTrue((self.root / "final.md").is_file())
        self.assertFalse(v12.exists())

    def test_rename_case_only_on_case_insensitive_fs(self) -> None:
        md = self.root / "readme.md"
        asset_dir = self.root / "assets" / "readme"
        asset_dir.mkdir(parents=True)
        (asset_dir / "a.png").write_bytes(b"PNG")
        md.write_text("![a](assets/readme/a.png)\n", encoding="utf-8")

        sync_assets.cmd_rename(md, "README", "assets/${filename}", prune_empty=True)
        entries = {p.name for p in self.root.iterdir()}
        asset_entries = {p.name for p in (self.root / "assets").iterdir()}
        self.assertIn("README.md", entries)
        self.assertIn("README", asset_entries)
        self.assertEqual(
            (self.root / "README.md").read_text(encoding="utf-8"),
            "![a](assets/README/a.png)\n",
        )

    def test_rename_preserves_crlf_line_endings(self) -> None:
        md = self.root / "win.md"
        md.write_bytes(b"line1\r\n![a](assets/win/1.png)\r\n")

        sync_assets.cmd_rename(md, "win2", "assets/${filename}", prune_empty=True)
        self.assertEqual(
            (self.root / "win2.md").read_bytes(),
            b"line1\r\n![a](assets/win2/1.png)\r\n",
        )

    def test_rename_aborts_on_md_or_asset_collision(self) -> None:
        md1 = self.root / "a.md"
        md2 = self.root / "b.md"
        md1.write_text("![x](assets/a/1.png)", encoding="utf-8")
        md2.write_text("existing", encoding="utf-8")
        (self.root / "assets" / "a").mkdir(parents=True)
        (self.root / "assets" / "a" / "1.png").write_bytes(b"1")

        with self.assertRaises(sync_assets.SyncError):
            sync_assets.cmd_rename(md1, "b", "assets/${filename}", prune_empty=True)
        self.assertTrue(md1.exists())
        self.assertTrue((self.root / "assets" / "a" / "1.png").exists())

        # Asset folder collision only
        (self.root / "assets" / "c").mkdir(parents=True)
        with self.assertRaises(sync_assets.SyncError):
            sync_assets.cmd_rename(md1, "c", "assets/${filename}", prune_empty=True)
        self.assertTrue(md1.exists())
        self.assertFalse((self.root / "c.md").exists())

    def test_move_syncs_md_and_assets_and_prunes_empty_parent(self) -> None:
        src_dir = self.root / "inbox"
        dst_dir = self.root / "notes"
        src_dir.mkdir()
        dst_dir.mkdir()

        md = src_dir / "note.md"
        asset_dir = src_dir / "assets" / "note"
        asset_dir.mkdir(parents=True)
        (asset_dir / "pic.png").write_bytes(b"PNG")
        md.write_text("![p](assets/note/pic.png)\n", encoding="utf-8")

        msg = sync_assets.cmd_move(md, str(dst_dir), "assets/${filename}", prune_empty=True)
        self.assertIn("已移动到 notes/", msg)
        self.assertFalse(md.exists())
        self.assertTrue((dst_dir / "note.md").is_file())
        self.assertTrue((dst_dir / "assets" / "note" / "pic.png").is_file())
        # Old empty assets/ parent should be pruned, but inbox/ itself remains!
        self.assertFalse((src_dir / "assets").exists())
        self.assertTrue(src_dir.is_dir())

    def test_move_keeps_non_empty_assets_parent_and_respects_keep_flag(self) -> None:
        src_dir = self.root / "src"
        dst_dir = self.root / "dst"
        src_dir.mkdir()
        dst_dir.mkdir()

        md = src_dir / "a.md"
        (src_dir / "assets" / "a").mkdir(parents=True)
        (src_dir / "assets" / "a" / "1.png").write_bytes(b"1")
        (src_dir / "assets" / "other").mkdir(parents=True)
        (src_dir / "assets" / "other" / "2.png").write_bytes(b"2")
        md.write_text("![1](assets/a/1.png)", encoding="utf-8")

        sync_assets.cmd_move(md, str(dst_dir), "assets/${filename}", prune_empty=True)
        self.assertTrue((src_dir / "assets" / "other" / "2.png").is_file())

        # Now move back with prune_empty=False -> dst/assets should remain
        sync_assets.cmd_move(dst_dir / "a.md", str(src_dir), "assets/${filename}", prune_empty=False)
        self.assertTrue((dst_dir / "assets").is_dir())

    def test_move_does_not_move_shared_folder_without_filename_token(self) -> None:
        src_dir = self.root / "src"
        dst_dir = self.root / "dst"
        src_dir.mkdir()
        dst_dir.mkdir()

        md = src_dir / "a.md"
        (src_dir / "images").mkdir()
        (src_dir / "images" / "shared.png").write_bytes(b"S")
        md.write_text("![s](images/shared.png)", encoding="utf-8")

        msg = sync_assets.cmd_move(md, str(dst_dir), "images", prune_empty=True)
        self.assertIn("未移动共享图片目录", msg)
        self.assertTrue((dst_dir / "a.md").is_file())
        self.assertTrue((src_dir / "images" / "shared.png").is_file())

    def test_move_rejects_moving_into_own_asset_dir(self) -> None:
        md = self.root / "a.md"
        asset_dir = self.root / "assets" / "a"
        asset_dir.mkdir(parents=True)
        md.write_text("hi", encoding="utf-8")

        with self.assertRaises(sync_assets.SyncError):
            sync_assets.cmd_move(md, str(asset_dir), "assets/${filename}", prune_empty=True)
        self.assertTrue(md.exists())

    def test_cli_entry_points(self) -> None:
        md = self.root / "cli.md"
        (self.root / "assets" / "cli").mkdir(parents=True)
        (self.root / "assets" / "cli" / "1.png").write_bytes(b"1")
        md.write_text("![1](assets/cli/1.png)\n", encoding="utf-8")

        code = sync_assets.main(
            [
                "rename",
                "--file",
                str(md),
                "--new-name",
                "cli-renamed",
                "--asset-template",
                "assets/${filename}",
                "--prune-empty-parents",
            ]
        )
        self.assertEqual(code, 0)
        self.assertTrue((self.root / "cli-renamed.md").is_file())
        self.assertTrue((self.root / "assets" / "cli-renamed" / "1.png").is_file())


if __name__ == "__main__":
    unittest.main()
