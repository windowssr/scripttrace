from __future__ import annotations

import re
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
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$")
_BOLD_RE = re.compile(r"^\*\*(.+?)\*\*\s*$")
_SPEAKER_LINE_RE = re.compile(
    r"^[*＿_]*([\u4e00-\u9fffA-Za-z0-9·•]{1,20})[*＿_]*\s*[：:]\s*(.*)$"
)
_CUE_RE = re.compile(r"^[*＿_]*([\u4e00-\u9fffA-Za-z0-9·•]{1,20})[*＿_]*$")
_ACTION_RE = re.compile(r"^[△▲∆▲]")


def load_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown", ".txt", ".fountain"}:
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        raise ValueError("无法识别文本编码，请另存为 UTF-8")
    if suffix in {".docx"}:
        doc = Document(str(path))
        return "\n".join(p.text for p in doc.paragraphs)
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
        if sc or _SCENE_HEADING_RE.match(stripped.strip("*").strip()):
            scene_index += 1
            scene = (sc.group(1).strip() if sc else stripped.strip("*").strip())[:40]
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
            looks_cue = len(name) <= 16 and not stripped.endswith("。")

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
