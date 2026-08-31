from __future__ import annotations

import re
from html import unescape
from io import BytesIO
from pathlib import Path

from docx import Document

_EPISODE_RE = re.compile(r"^(?:#{1,3}\s*)?(?:第\s*(\d+)\s*集|EPISODE\s+(\d+))\b", re.I)
_SCENE_RE = re.compile(
    r"^(?:#{1,3}\s*|\*\*)?(?:场景|場次|SCENE)\s*[:：]?\s*([^\s*]+)",
    re.I,
)
_SCENE_HEADING_RE = re.compile(
    r"^(?:\*\*)?(INT\.?/EXT\.?|INT\.?|EXT\.?|内景|外景|内\/外)",
    re.I,
)
# 国产剧场次头：1-1 客厅 内 日
_CN_SLUGLINE_RE = re.compile(
    r"^(?:#{1,3}\s*|\*\*)?(\d{1,3})\s*[-－.、]\s*(\d{1,3})\b",
)
_CN_SLUGLINE_HINT_RE = re.compile(
    r"(?:^|\s)(内景|外景|内/外|外/内|内|外|日|夜|晨|黄昏|傍晚|清晨|凌晨|深夜)(?:\s|$)"
)
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_BOLD_RE = re.compile(r"^\*\*(.+?)\*\*\s*$")
_NAME = r"[\u4e00-\u9fffA-Za-z0-9·•]{1,20}"
_PAREN = r"\s*[（(][^）)\n]{1,12}[）)]"
_SPEAKER_LINE_RE = re.compile(
    rf"^[*＿_]*({_NAME}(?:{_PAREN})?)[*＿_]*\s*[：:]\s*(.*)$"
)
_CUE_RE = re.compile(rf"^[*＿_]*({_NAME}(?:{_PAREN})?)[*＿_]*$")
_ACTION_RE = re.compile(r"^[△▲∆▲]")


def _cn_slugline(stripped: str) -> re.Match[str] | None:
    """Match C-drama sluglines like '1-1 谢氏影视发布厅 内 日'."""
    s = stripped.strip("*").strip()
    m = _CN_SLUGLINE_RE.match(s)
    if not m:
        return None
    rest = s[m.end() :].strip()
    if not rest:
        return None
    if not _CN_SLUGLINE_HINT_RE.search(rest):
        return None
    return m


def _decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法识别文本编码，请另存为 UTF-8")


def _html_to_text(raw: bytes) -> str:
    html = _decode_bytes(raw)
    pres = re.findall(r"<pre\b[^>]*>(.*?)</pre>", html, flags=re.I | re.S)
    if pres:
        chunks = []
        for chunk in pres:
            chunk = re.sub(r"<br\s*/?>", "\n", chunk, flags=re.I)
            chunk = re.sub(r"<[^>]+>", "", chunk)
            chunks.append(unescape(chunk))
        text = "\n\n".join(chunks).strip()
        if text:
            return text
    html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", html)
    html = re.sub(r"(?is)<br\s*/?>", "\n", html)
    html = re.sub(r"(?is)</p>", "\n", html)
    html = re.sub(r"<[^>]+>", "\n", html)
    lines = [unescape(line).strip() for line in html.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _looks_like_html(raw: bytes) -> bool:
    head = raw.lstrip()[:200].lower()
    return head.startswith(b"<!doctype") or head.startswith(b"<html") or head.startswith(b"<html ")


def load_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown", ".txt", ".fountain"}:
        return _decode_bytes(path.read_bytes())
    if suffix in {".docx"}:
        raw = path.read_bytes()
        if _looks_like_html(raw):
            text = _html_to_text(raw)
            if not text:
                raise ValueError("文件是网页格式但没有正文，请用 Word 另存为 .docx 或 .txt")
            return text
        if raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
            raise ValueError("这是旧版 .doc，请用 Word/WPS「另存为」.docx 后再导入")
        if not raw.startswith(b"PK"):
            raise ValueError(
                "不是有效的 Word .docx（真实 .docx 是压缩包）。"
                "请用 Word/WPS「另存为」.docx，或另存为 .txt / .md 再导入"
            )
        try:
            doc = Document(BytesIO(raw))
        except Exception as exc:
            raise ValueError(f"无法解析 Word 文件，请用 Word 另存为 .docx 后再试：{exc}") from exc
        lines = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                lines.append("\t".join(cell.text for cell in row.cells))
        return "\n".join(lines)
    raise ValueError(f"不支持的文件类型: {suffix}（请上传 .md / .txt / .docx）")


def parse_screenplay(text: str) -> list[dict]:
    """Split a screenplay into labeled blocks for side-by-side editing."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[dict] = []
    episode = ""
    scene = ""
    pending_speaker: str | None = None
    scene_index = 0

    def add(kind: str, body: str, speaker: str | None = None) -> None:
        nonlocal scene
        body = body.strip("\n")
        if body.strip() == "" and kind == "other":
            return
        sid = scene
        if kind == "scene" and not sid:
            sid = str(scene_index)
        blocks.append(
            {
                "id": f"b{len(blocks) + 1:04d}",
                "kind": kind,
                "original": body,
                "revised": body,
                "speaker": speaker,
                "episode": episode or None,
                "scene": sid or None,
                "note": "",
                "score": None,
            }
        )

    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if stripped in {"", "---", "***", "* * *"}:
            pending_speaker = None
            i += 1
            continue

        ep = _EPISODE_RE.match(stripped.strip("*").strip())
        if ep:
            episode = ep.group(1) or ep.group(2)
            scene = ""
            pending_speaker = None
            add("episode", stripped)
            i += 1
            continue

        sc = _SCENE_RE.match(stripped.strip("*").strip())
        slug = _cn_slugline(stripped)
        if sc or _SCENE_HEADING_RE.match(stripped.strip("*").strip()) or slug:
            scene_index += 1
            if sc:
                scene = sc.group(1).strip()[:40]
            elif slug:
                scene = f"{slug.group(1)}-{slug.group(2)}"
            else:
                scene = stripped.strip("*").strip()[:40]
            pending_speaker = None
            add("scene", stripped)
            i += 1
            continue

        heading = _MD_HEADING_RE.match(stripped)
        if heading:
            pending_speaker = None
            add("heading", stripped)
            i += 1
            continue

        speaker_line = _SPEAKER_LINE_RE.match(stripped)
        if speaker_line:
            pending_speaker = None
            add("dialogue", speaker_line.group(2).strip(), speaker_line.group(1))
            i += 1
            continue

        bold = _BOLD_RE.match(stripped)
        cue = _CUE_RE.match(stripped.strip("*").strip())
        looks_cue = False
        name = None
        if bold:
            name = bold.group(1).strip()
            looks_cue = 1 <= len(name) <= 20 and "：" not in name and ":" not in name
        elif cue and not _ACTION_RE.match(stripped):
            name = cue.group(1)
            looks_cue = len(name) <= 24 and not stripped.endswith("。")

        if looks_cue and name:
            nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
            if nxt and not _SPEAKER_LINE_RE.match(nxt) and not _MD_HEADING_RE.match(nxt):
                pending_speaker = None
                add("dialogue", nxt, name)
                i += 2
                continue
            pending_speaker = name
            i += 1
            continue

        if pending_speaker:
            add("dialogue", stripped, pending_speaker)
            pending_speaker = None
            i += 1
            continue

        kind = "action" if _ACTION_RE.match(stripped) else "other"
        add(kind, stripped)
        i += 1

    if not blocks:
        add("other", text.strip() or text)
    return blocks
