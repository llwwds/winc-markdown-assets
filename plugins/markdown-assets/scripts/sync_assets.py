#!/usr/bin/env python3
"""Sync companion asset folders and Markdown links when renaming or moving notes."""

from __future__ import annotations

import argparse
import os
import posixpath
import re
import shutil
import sys
import tempfile
import urllib.parse
import uuid
from pathlib import Path
from typing import List, Optional, Tuple

FILENAME_TOKEN = "${filename}"
MARKDOWN_EXTENSIONS = {".md", ".markdown", ".mdown", ".mkd", ".mkdn"}
URL_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
PERCENT_ESCAPE_RE = re.compile(r"%[0-9A-Fa-f]{2}")
FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
WIKILINK_RE = re.compile(r"(!?\[\[)([^\]\r\n]+)(\]\])")
HTML_IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
HTML_SRC_RE = re.compile(
    r"""(\bsrc\s*=\s*)(?:"([^"\r\n]*)"|'([^'\r\n]*)')""",
    re.IGNORECASE,
)
REF_DEF_RE = re.compile(
    r"""^([ ]{0,3}\[(?:[^\]\\]|\\.)+\]:[ \t]*)(<[^>\r\n]+>|\S+)""",
    re.MULTILINE,
)


class SyncError(Exception):
    """Expected user-facing operational error."""


def normalize_rel_template(template: str, stem: str) -> Tuple[str, bool]:
    """Resolve asset folder template into a normalized relative POSIX path.

    Returns (normalized_posix_rel, has_filename_token).
    """
    raw = template.strip()
    if not raw:
        raise SyncError("图片目录模板不能为空。")
    has_token = FILENAME_TOKEN in raw
    expanded = raw.replace(FILENAME_TOKEN, stem).replace("\\", "/")
    if expanded.startswith("/") or re.match(r"^[A-Za-z]:/", expanded):
        raise SyncError(f"图片目录模板必须是相对路径：{template}")
    normalized = posixpath.normpath(expanded)
    if normalized in ("", "."):
        raise SyncError(f"图片目录模板不能直接指向文档所在目录本身：{template}")
    return normalized, has_token


def is_path_within(child: Path, parent: Path) -> bool:
    """Return True if resolved child is strictly inside or equal to resolved parent."""
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def same_fs_entry(a: Path, b: Path) -> bool:
    """Return True if both paths exist and point to the exact same filesystem entry."""
    if not (a.exists() and b.exists()):
        return False
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def move_path_safe(src: Path, dst: Path) -> None:
    """Move a file or directory safely, handling case-only renames on case-insensitive FS."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if same_fs_entry(src, dst):
        if src.name == dst.name and src.parent.resolve() == dst.parent.resolve():
            return
        tmp = src.parent / f".winc-md-assets-tmp-{uuid.uuid4().hex}"
        src.rename(tmp)
        try:
            tmp.rename(dst)
        except Exception:
            if tmp.exists() and not src.exists():
                tmp.rename(src)
            raise
    else:
        shutil.move(str(src), str(dst))


def atomic_write_text(target: Path, content: str) -> None:
    """Atomically replace target file's UTF-8 content without altering line endings."""
    data = content.encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".winc-md-assets-", dir=str(target.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        try:
            st = target.stat()
            os.chmod(tmp_path, st.st_mode)
        except OSError:
            pass
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def prune_empty_parents(path: Path, stop_at: Path) -> List[Path]:
    """Remove empty directories from path.parent upward, strictly inside stop_at."""
    removed: List[Path] = []
    stop_resolved = stop_at.resolve()
    cur = path.parent
    while True:
        try:
            cur_resolved = cur.resolve()
        except OSError:
            break
        if cur_resolved == stop_resolved:
            break
        try:
            cur_resolved.relative_to(stop_resolved)
        except ValueError:
            break
        try:
            cur.rmdir()
            removed.append(cur)
        except OSError:
            break
        cur = cur.parent
    return removed


def normalize_new_filename(old_path: Path, raw_new_name: str) -> str:
    """Validate and normalize the new Markdown file name."""
    name = raw_new_name.strip()
    if not name:
        raise SyncError("新文件名不能为空。")
    if "/" in name or "\\" in name or "\0" in name:
        raise SyncError("新文件名不能包含路径分隔符（如需移动目录请使用「移动 Markdown」命令）。")
    if name in (".", ".."):
        raise SyncError("新文件名无效。")
    old_ext = old_path.suffix or ".md"
    lower_name = name.lower()
    if any(lower_name.endswith(ext) for ext in MARKDOWN_EXTENSIONS) or lower_name.endswith(
        old_ext.lower()
    ):
        final_name = name
    else:
        final_name = f"{name}{old_ext}"
    if Path(final_name).stem in ("", ".", ".."):
        raise SyncError("新文件名缺少有效的主文件名。")
    return final_name


def needs_angle_brackets(dest: str) -> bool:
    """Match CommonMark & Winc's rule for wrapping link destinations in <...>."""
    if dest.startswith("<") or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in dest):
        return True
    depth = 0
    escaped = False
    for ch in dest:
        if ch == "(" and not escaped:
            depth += 1
        elif ch == ")" and not escaped:
            depth -= 1
            if depth < 0:
                return True
        escaped = ch == "\\" and not escaped
    return depth != 0


def format_markdown_dest(dest: str, was_bracketed: bool) -> str:
    """Format a Markdown link destination, wrapping in <...> when needed."""
    if was_bracketed or needs_angle_brackets(dest):
        escaped = dest.replace("<", "\\<").replace(">", "\\>")
        return f"<{escaped}>"
    return dest


def split_query_fragment(url: str) -> Tuple[str, str]:
    """Split a URL into (path_part, query_and_or_fragment)."""
    cut = len(url)
    for marker in ("?", "#"):
        idx = url.find(marker)
        if idx != -1 and idx < cut:
            cut = idx
    return url[:cut], url[cut:]


def rewrite_asset_url(
    raw_url: str,
    old_rel_posix: str,
    new_rel_posix: str,
) -> Optional[str]:
    """Rewrite raw_url if it points inside old_rel_posix. Returns new URL or None."""
    if not raw_url or raw_url.startswith("#") or URL_SCHEME_RE.match(raw_url):
        return None
    path_part, suffix = split_query_fragment(raw_url)
    if not path_part or path_part.startswith("/") or path_part.startswith("\\"):
        return None

    sep = "\\" if ("\\" in path_part and "/" not in path_part) else "/"
    had_dot_slash = False
    working = path_part
    if working.startswith("./") or working.startswith(".\\"):
        had_dot_slash = True
        working = working[2:]

    raw_segments = re.split(r"[/\\]", working)
    old_segments = old_rel_posix.split("/")
    new_segments = new_rel_posix.split("/")

    if len(raw_segments) <= len(old_segments):
        return None

    decoded_prefix = [urllib.parse.unquote(seg) for seg in raw_segments[: len(old_segments)]]
    if decoded_prefix != old_segments:
        return None

    raw_prefix = "/".join(raw_segments[: len(old_segments)])
    use_percent_encoding = bool(PERCENT_ESCAPE_RE.search(raw_prefix))
    if use_percent_encoding:
        encoded_new = [urllib.parse.quote(seg, safe="") for seg in new_segments]
    else:
        encoded_new = new_segments

    rebuilt_segments = encoded_new + raw_segments[len(old_segments) :]
    prefix = f".{sep}" if had_dot_slash else ""
    rebuilt = f"{prefix}{sep.join(rebuilt_segments)}{suffix}"
    if rebuilt == raw_url:
        return None
    return rebuilt


def split_fenced_code(text: str) -> List[Tuple[bool, str]]:
    """Split Markdown text into (is_fenced_code, chunk) segments."""
    segments: List[Tuple[bool, str]] = []
    buf: List[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in text.splitlines(keepends=True):
        stripped = line.rstrip("\r\n")
        if not in_fence:
            m = FENCE_OPEN_RE.match(stripped)
            if m:
                marker, info = m.group(1), m.group(2)
                if not (marker[0] == "`" and "`" in info):
                    if buf:
                        segments.append((False, "".join(buf)))
                        buf = []
                    in_fence = True
                    fence_char = marker[0]
                    fence_len = len(marker)
                    buf.append(line)
                    continue
            buf.append(line)
        else:
            buf.append(line)
            close_re = re.compile(rf"^[ ]{{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$")
            if close_re.match(stripped):
                segments.append((True, "".join(buf)))
                buf = []
                in_fence = False
                fence_char = ""
                fence_len = 0

    if buf:
        segments.append((in_fence, "".join(buf)))
    return segments


def split_inline_code(text: str) -> List[Tuple[bool, str]]:
    """Split a non-fenced Markdown chunk into (is_inline_code, chunk) segments."""
    segments: List[Tuple[bool, str]] = []
    n = len(text)
    pos = 0
    plain_start = 0

    while pos < n:
        if text[pos] == "\\" and pos + 1 < n:
            pos += 2
            continue
        if text[pos] != "`":
            pos += 1
            continue

        tick_end = pos
        while tick_end < n and text[tick_end] == "`":
            tick_end += 1
        tick_len = tick_end - pos

        search = tick_end
        close_start = -1
        while search < n:
            idx = text.find("`", search)
            if idx == -1:
                break
            run_end = idx
            while run_end < n and text[run_end] == "`":
                run_end += 1
            if run_end - idx == tick_len:
                close_start = idx
                close_end = run_end
                break
            search = run_end

        if close_start != -1:
            if pos > plain_start:
                segments.append((False, text[plain_start:pos]))
            segments.append((True, text[pos:close_end]))
            pos = close_end
            plain_start = close_end
        else:
            pos = tick_end

    if plain_start < n:
        segments.append((False, text[plain_start:]))
    return segments


def rewrite_inline_markdown_links(
    text: str,
    old_rel_posix: str,
    new_rel_posix: str,
) -> Tuple[str, int]:
    """Rewrite standard Markdown inline links/images in non-code text."""
    out: List[str] = []
    count = 0
    n = len(text)
    i = 0

    while i < n:
        if text[i] == "\\" and i + 1 < n:
            out.append(text[i : i + 2])
            i += 2
            continue
        if text[i] == "]" and i + 1 < n and text[i + 1] == "(":
            out.append("](")
            i += 2
            dest_start = i
            while i < n and text[i] in (" ", "\t"):
                i += 1
            lead_ws = text[dest_start:i]

            if i < n and text[i] == "<":
                j = i + 1
                escaped = False
                closed = False
                while j < n and text[j] not in ("\r", "\n"):
                    if text[j] == ">" and not escaped:
                        closed = True
                        break
                    escaped = text[j] == "\\" and not escaped
                    j += 1
                if closed:
                    raw_dest = text[i + 1 : j].replace("\\<", "<").replace("\\>", ">")
                    rewritten = rewrite_asset_url(raw_dest, old_rel_posix, new_rel_posix)
                    if rewritten is not None:
                        out.append(lead_ws)
                        out.append(format_markdown_dest(rewritten, was_bracketed=True))
                        count += 1
                        i = j + 1
                        continue
                out.append(lead_ws)
                continue

            j = i
            depth = 0
            escaped = False
            while j < n:
                ch = text[j]
                if ch in (" ", "\t", "\r", "\n"):
                    break
                if ch == "(" and not escaped:
                    depth += 1
                elif ch == ")" and not escaped:
                    if depth == 0:
                        break
                    depth -= 1
                escaped = ch == "\\" and not escaped
                j += 1

            # Also handle legacy unbracketed paths with raw spaces like `assets/old name/img (1).png`
            # (with or without a trailing quoted title `"..."` / `'...'`).
            end_dest = j
            if j < n and text[j] in (" ", "\t"):
                k = j
                close_depth = depth
                close_escaped = False
                while k < n and text[k] not in ("\r", "\n"):
                    ch = text[k]
                    if ch == "(" and not close_escaped:
                        close_depth += 1
                    elif ch == ")" and not close_escaped:
                        if close_depth == 0:
                            break
                        close_depth -= 1
                    close_escaped = ch == "\\" and not close_escaped
                    k += 1
                if k < n and text[k] == ")":
                    span = text[i:k]
                    title_match = re.search(r"""[ \t]+(?:"[^"\r\n]*"|'[^'\r\n]*')[ \t]*$""", span)
                    candidate_end = i + title_match.start() if title_match else k
                    candidate_end = i + len(text[i:candidate_end].rstrip(" \t"))
                    if candidate_end > j:
                        end_dest = candidate_end

            raw_dest = text[i:end_dest]
            if raw_dest:
                rewritten = rewrite_asset_url(raw_dest, old_rel_posix, new_rel_posix)
                if rewritten is not None:
                    out.append(lead_ws)
                    out.append(format_markdown_dest(rewritten, was_bracketed=False))
                    count += 1
                    i = end_dest
                    continue

            out.append(lead_ws)
            continue

        out.append(text[i])
        i += 1

    return "".join(out), count


def rewrite_wikilinks(
    text: str,
    old_rel_posix: str,
    new_rel_posix: str,
) -> Tuple[str, int]:
    """Rewrite Obsidian-style ![[assets/old/...]] and [[assets/old/...]] links."""
    count = 0

    def repl(match: re.Match[str]) -> str:
        nonlocal count
        prefix, inner, suffix = match.group(1), match.group(2), match.group(3)
        pipe_idx = inner.find("|")
        if pipe_idx != -1:
            target_part, alias_part = inner[:pipe_idx], inner[pipe_idx:]
        else:
            target_part, alias_part = inner, ""
        rewritten = rewrite_asset_url(target_part.strip(), old_rel_posix, new_rel_posix)
        if rewritten is None:
            return match.group(0)
        count += 1
        return f"{prefix}{rewritten}{alias_part}{suffix}"

    return WIKILINK_RE.sub(repl, text), count


def rewrite_html_images(
    text: str,
    old_rel_posix: str,
    new_rel_posix: str,
) -> Tuple[str, int]:
    """Rewrite <img src="..."> tags pointing to old_rel_posix."""
    count = 0

    def repl_img(img_match: re.Match[str]) -> str:
        def repl_src(src_match: re.Match[str]) -> str:
            nonlocal count
            attr_prefix = src_match.group(1)
            if src_match.group(2) is not None:
                quote = '"'
                raw_url = src_match.group(2)
            else:
                quote = "'"
                raw_url = src_match.group(3)
            rewritten = rewrite_asset_url(raw_url, old_rel_posix, new_rel_posix)
            if rewritten is None:
                return src_match.group(0)
            count += 1
            return f"{attr_prefix}{quote}{rewritten}{quote}"

        return HTML_SRC_RE.sub(repl_src, img_match.group(0))

    return HTML_IMG_RE.sub(repl_img, text), count


def rewrite_reference_definitions(
    text: str,
    old_rel_posix: str,
    new_rel_posix: str,
) -> Tuple[str, int]:
    """Rewrite Markdown reference-style link definitions like [id]: assets/old/img.png."""
    count = 0

    def repl(match: re.Match[str]) -> str:
        nonlocal count
        prefix, raw_dest = match.group(1), match.group(2)
        was_bracketed = raw_dest.startswith("<") and raw_dest.endswith(">")
        inner = raw_dest[1:-1].replace("\\<", "<").replace("\\>", ">") if was_bracketed else raw_dest
        rewritten = rewrite_asset_url(inner, old_rel_posix, new_rel_posix)
        if rewritten is None:
            return match.group(0)
        count += 1
        return f"{prefix}{format_markdown_dest(rewritten, was_bracketed=was_bracketed)}"

    return REF_DEF_RE.sub(repl, text), count


def rewrite_markdown_links(
    content: str,
    old_rel_posix: str,
    new_rel_posix: str,
) -> Tuple[str, int]:
    """Rewrite all relative links targeting old_rel_posix while skipping code blocks/spans."""
    if old_rel_posix == new_rel_posix:
        return content, 0

    total = 0
    rebuilt_fenced: List[str] = []

    for is_fenced, chunk in split_fenced_code(content):
        if is_fenced:
            rebuilt_fenced.append(chunk)
            continue

        chunk, c_ref = rewrite_reference_definitions(chunk, old_rel_posix, new_rel_posix)
        total += c_ref

        rebuilt_inline: List[str] = []
        for is_code, piece in split_inline_code(chunk):
            if is_code:
                rebuilt_inline.append(piece)
                continue
            piece, c_md = rewrite_inline_markdown_links(piece, old_rel_posix, new_rel_posix)
            piece, c_wiki = rewrite_wikilinks(piece, old_rel_posix, new_rel_posix)
            piece, c_html = rewrite_html_images(piece, old_rel_posix, new_rel_posix)
            total += c_md + c_wiki + c_html
            rebuilt_inline.append(piece)

        rebuilt_fenced.append("".join(rebuilt_inline))

    return "".join(rebuilt_fenced), total


def cmd_rename(
    file_path: Path,
    new_name_raw: str,
    asset_template: str,
    prune_empty: bool,
) -> str:
    """Rename a Markdown file together with its companion asset folder and relative links."""
    if not file_path.is_file():
        raise SyncError(f"找不到 Markdown 文件：{file_path}")

    parent_dir = file_path.parent
    new_filename = normalize_new_filename(file_path, new_name_raw)
    new_md = parent_dir / new_filename

    if new_md.name == file_path.name:
        return f"文件名未变化：{file_path.name}"

    is_case_only_md = same_fs_entry(file_path, new_md)
    if new_md.exists() and not is_case_only_md:
        raise SyncError(f"目标文件已存在，已取消操作：{new_md.name}")

    old_stem = file_path.stem
    new_stem = new_md.stem
    old_rel, has_token = normalize_rel_template(asset_template, old_stem)
    new_rel, _ = normalize_rel_template(asset_template, new_stem)

    old_asset_dir = parent_dir.joinpath(*old_rel.split("/"))
    new_asset_dir = parent_dir.joinpath(*new_rel.split("/"))

    should_move_assets = has_token and old_asset_dir.is_dir() and old_rel != new_rel
    if should_move_assets:
        is_case_only_assets = same_fs_entry(old_asset_dir, new_asset_dir)
        if new_asset_dir.exists() and not is_case_only_assets:
            raise SyncError(f"目标图片目录已存在，已取消操作：{new_rel}")

    try:
        original_text = file_path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SyncError(f"文件不是有效的 UTF-8 编码，无法重写链接：{exc}") from exc

    rewritten_text, link_count = (
        rewrite_markdown_links(original_text, old_rel, new_rel)
        if has_token and old_rel != new_rel
        else (original_text, 0)
    )

    moved_assets = False
    moved_md = False
    try:
        if should_move_assets:
            move_path_safe(old_asset_dir, new_asset_dir)
            moved_assets = True

        move_path_safe(file_path, new_md)
        moved_md = True

        if link_count > 0:
            atomic_write_text(new_md, rewritten_text)
    except Exception as exc:
        if moved_md and new_md.exists() and not file_path.exists():
            try:
                move_path_safe(new_md, file_path)
            except Exception:
                pass
        if moved_assets and new_asset_dir.exists() and not old_asset_dir.exists():
            try:
                move_path_safe(new_asset_dir, old_asset_dir)
            except Exception:
                pass
        raise SyncError(f"重命名失败，已尝试回滚：{exc}") from exc

    if moved_assets and prune_empty:
        prune_empty_parents(old_asset_dir, parent_dir)

    details: List[str] = []
    if moved_assets:
        details.append(f"同步目录 {new_rel}")
    elif not has_token:
        details.append("共享目录未变动")
    else:
        details.append("无关联图片目录")
    if link_count > 0:
        details.append(f"更新 {link_count} 处链接")
    return f"已重命名：{file_path.name} -> {new_md.name}（{'，'.join(details)}）"


def cmd_move(
    file_path: Path,
    target_dir_raw: str,
    asset_template: str,
    prune_empty: bool,
) -> str:
    """Move a Markdown file together with its dedicated companion asset folder."""
    if not file_path.is_file():
        raise SyncError(f"找不到 Markdown 文件：{file_path}")

    target_text = target_dir_raw.strip()
    if not target_text:
        raise SyncError("目标目录不能为空。")

    target_dir = Path(os.path.expanduser(target_text))
    if not target_dir.is_absolute():
        target_dir = file_path.parent / target_dir

    if target_dir.exists() and not target_dir.is_dir():
        raise SyncError(f"目标路径不是文件夹：{target_dir}")

    source_dir = file_path.parent
    if target_dir.exists() and same_fs_entry(source_dir, target_dir):
        return f"文件已在目标目录中：{file_path.name}"

    rel_posix, has_token = normalize_rel_template(asset_template, file_path.stem)
    old_asset_dir = source_dir.joinpath(*rel_posix.split("/"))
    new_md = target_dir / file_path.name
    new_asset_dir = target_dir.joinpath(*rel_posix.split("/"))

    if new_md.exists():
        raise SyncError(f"目标目录已存在同名文件，已取消操作：{new_md.name}")

    should_move_assets = has_token and old_asset_dir.is_dir()
    if should_move_assets:
        if target_dir.exists() and is_path_within(target_dir, old_asset_dir):
            raise SyncError("不能将文档移动到它自己的图片目录内部。")
        if new_asset_dir.exists():
            raise SyncError(f"目标目录已存在同名图片目录，已取消操作：{rel_posix}")

    target_dir.mkdir(parents=True, exist_ok=True)

    moved_assets = False
    try:
        if should_move_assets:
            move_path_safe(old_asset_dir, new_asset_dir)
            moved_assets = True
        move_path_safe(file_path, new_md)
    except Exception as exc:
        if moved_assets and new_asset_dir.exists() and not old_asset_dir.exists():
            try:
                move_path_safe(new_asset_dir, old_asset_dir)
            except Exception:
                pass
        raise SyncError(f"移动失败，已尝试回滚：{exc}") from exc

    if moved_assets and prune_empty:
        prune_empty_parents(old_asset_dir, source_dir)

    if moved_assets:
        status = f"同步移动目录 {rel_posix}，相对链接保持有效"
    elif not has_token:
        status = "图片目录模板不含 ${filename}，未移动共享图片目录"
    else:
        status = "无关联图片目录"
    return f"已移动到 {target_dir.name}/：{file_path.name}（{status}）"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sync_assets.py",
        description="Sync Markdown companion asset folders and relative links.",
    )
    sub = parser.add_subparsers(dest="action", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--file", required=True, help="Path to the Markdown file")
    common.add_argument(
        "--asset-template",
        default="assets/${filename}",
        help="Asset folder template relative to the Markdown file directory",
    )
    prune_group = common.add_mutually_exclusive_group()
    prune_group.add_argument(
        "--prune-empty-parents",
        dest="prune_empty",
        action="store_true",
        default=True,
        help="Remove empty intermediate parent directories after moving assets",
    )
    prune_group.add_argument(
        "--keep-empty-parents",
        dest="prune_empty",
        action="store_false",
        help="Keep empty intermediate parent directories after moving assets",
    )

    p_rename = sub.add_parser("rename", parents=[common], help="Rename a Markdown file and sync assets")
    p_rename.add_argument("--new-name", required=True, help="New Markdown file name (with or without .md)")

    p_move = sub.add_parser("move", parents=[common], help="Move a Markdown file and sync assets")
    p_move.add_argument("--target-dir", required=True, help="Destination directory path")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        file_path = Path(args.file)
        if args.action == "rename":
            message = cmd_rename(
                file_path=file_path,
                new_name_raw=args.new_name,
                asset_template=args.asset_template,
                prune_empty=args.prune_empty,
            )
        else:
            message = cmd_move(
                file_path=file_path,
                target_dir_raw=args.target_dir,
                asset_template=args.asset_template,
                prune_empty=args.prune_empty,
            )
        print(message)
        return 0
    except SyncError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
