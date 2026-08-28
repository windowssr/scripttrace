from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripttrace.diff import changed, iter_ops
from scripttrace.parse import load_text, parse_screenplay

DEFAULT_INSTRUCTION = (
    "把下面这场戏的台词改得更像人说的话。只改台词，不增删剧情，不换说话人，不改条数。"
    "情绪不要写进台词。保留每个角色的口吻。"
)


def default_root() -> Path:
    return Path.home() / ".scripttrace" / "projects"


class ProjectStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else default_root()
        self.root.mkdir(parents=True, exist_ok=True)

    def _dir(self, project_id: str) -> Path:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{6,64}", project_id):
            raise FileNotFoundError(project_id)
        path = (self.root / project_id).resolve()
        if self.root.resolve() not in path.parents and path != self.root.resolve():
            raise FileNotFoundError(project_id)
        return path

    def list_projects(self) -> list[dict]:
        items = []
        for child in sorted(self.root.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True):
            meta = child / "project.json"
            if meta.is_file():
                data = json.loads(meta.read_text(encoding="utf-8"))
                source = data.get("source") or {}
                filename = source.get("filename")
                items.append(
                    {
                        "id": data["id"],
                        "title": data.get("title") or Path(filename or "未命名").stem,
                        "updated_at": data.get("updated_at"),
                        "block_count": len(data.get("blocks") or []),
                        "source_filename": filename,
                    }
                )
        return items

    def get(self, project_id: str) -> dict:
        path = self._dir(project_id) / "project.json"
        if not path.is_file():
            raise FileNotFoundError(project_id)
        return json.loads(path.read_text(encoding="utf-8"))

    def create_from_file(self, upload_path: Path, filename: str) -> dict:
        text = load_text(upload_path)
        blocks = parse_screenplay(text)
        project_id = uuid.uuid4().hex[:12]
        dest = self.root / project_id
        dest.mkdir(parents=True, exist_ok=False)
        suffix = Path(filename).suffix.lower() or upload_path.suffix.lower()
        stored_name = f"original{suffix}"
        (dest / stored_name).write_bytes(upload_path.read_bytes())
        title = Path(filename).stem or "未命名"
        now = _now()
        data = {
            "schema": "scripttrace.v1",
            "id": project_id,
            "title": title,
            "created_at": now,
            "updated_at": now,
            "source": {
                "filename": filename,
                "format": suffix.lstrip("."),
                "stored_as": stored_name,
            },
            "instruction": DEFAULT_INSTRUCTION,
            "blocks": blocks,
        }
        self._write(dest / "project.json", data)
        return data

    def save_blocks(self, project_id: str, blocks: list[dict], title: str | None = None) -> dict:
        data = self.get(project_id)
        by_id = {b["id"]: b for b in data["blocks"]}
        for incoming in blocks:
            bid = incoming.get("id")
            if bid not in by_id:
                continue
            # Original text is immutable; ignore any client-sent "original".
            if incoming.get("revised") is not None:
                by_id[bid]["revised"] = str(incoming["revised"])
            if "note" in incoming:
                by_id[bid]["note"] = str(incoming.get("note") or "")
            if "score" in incoming:
                by_id[bid]["score"] = _clamp_score(incoming.get("score"))
        data["blocks"] = [by_id[b["id"]] for b in data["blocks"]]
        if title is not None:
            cleaned = title.strip() or Path((data.get("source") or {}).get("filename") or "未命名").stem
            data["title"] = cleaned
        data["updated_at"] = _now()
        self._write(self._dir(project_id) / "project.json", data)
        return data

    def rename(self, project_id: str, title: str) -> dict:
        return self.save_blocks(project_id, [], title=title)

    def delete(self, project_id: str) -> None:
        path = self._dir(project_id)
        if not (path / "project.json").is_file():
            raise FileNotFoundError(project_id)
        shutil.rmtree(path)

    def export_payload(self, project_id: str) -> dict[str, Any]:
        data = self.get(project_id)
        blocks = []
        sft = []
        for block in data["blocks"]:
            original = block["original"]
            revised = block.get("revised", original)
            item = {
                **block,
                "changed": changed(original, revised),
                "ops": iter_ops(original, revised),
                "note": block.get("note") or "",
                "score": _clamp_score(block.get("score")),
            }
            blocks.append(item)
            if item["changed"] and item.get("kind") == "dialogue":
                sft.append(_to_sft(data, item))
        return {
            "schema": "scripttrace.v1",
            "id": data["id"],
            "title": data.get("title"),
            "source": data.get("source"),
            "exported_at": _now(),
            "instruction": data.get("instruction", DEFAULT_INSTRUCTION),
            "blocks": blocks,
            "sft": [row for row in sft if row],
        }

    def export_trace(self, project_id: str) -> dict[str, Any]:
        payload = self.export_payload(project_id)
        traces = []
        for block in payload["blocks"]:
            if not block.get("changed"):
                continue
            ops = block.get("ops") or []
            traces.append(
                {
                    "block_id": block["id"],
                    "kind": block.get("kind"),
                    "speaker": block.get("speaker"),
                    "episode": block.get("episode"),
                    "scene": block.get("scene"),
                    "original": block["original"],
                    "revised": block.get("revised"),
                    "ops": ops,
                    "deleted": [o.get("text") for o in ops if o.get("op") == "delete"],
                    "inserted": [o.get("text") for o in ops if o.get("op") == "insert"],
                    "note": block.get("note") or "",
                    "score": block.get("score"),
                }
            )
        return {
            "schema": "scripttrace.trace.v1",
            "id": payload["id"],
            "title": payload.get("title"),
            "source": payload.get("source"),
            "exported_at": payload.get("exported_at"),
            "changed_count": len(traces),
            "traces": traces,
        }

    def preview_payload(self, project_id: str, sample_limit: int = 40) -> dict[str, Any]:
        data = self.get(project_id)
        raw_blocks = data.get("blocks") or []
        exported_at = _now()
        full_blocks: list[dict[str, Any]] = []
        traces: list[dict[str, Any]] = []
        sft_rows: list[dict[str, Any]] = []
        changed_count = 0
        annotated = 0
        scored = 0
        sft_count = 0

        for block in raw_blocks:
            original = block["original"]
            revised = block.get("revised", original)
            is_changed = changed(original, revised)
            note = block.get("note") or ""
            score = _clamp_score(block.get("score"))
            if is_changed:
                changed_count += 1
            if str(note).strip():
                annotated += 1
            if score:
                scored += 1

            want_full = len(full_blocks) < sample_limit
            want_trace = is_changed and len(traces) < sample_limit
            want_sft = (
                is_changed
                and block.get("kind") == "dialogue"
                and len(sft_rows) < sample_limit
            )
            ops = iter_ops(original, revised) if want_full or want_trace else []
            item = {
                **block,
                "changed": is_changed,
                "ops": ops,
                "note": note,
                "score": score,
            }
            if want_full:
                full_blocks.append(item)
            if is_changed and block.get("kind") == "dialogue":
                sft_count += 1
                if want_sft:
                    row = _to_sft(data, item)
                    if row:
                        sft_rows.append(row)
            if want_trace:
                traces.append(
                    {
                        "block_id": block["id"],
                        "kind": block.get("kind"),
                        "speaker": block.get("speaker"),
                        "episode": block.get("episode"),
                        "scene": block.get("scene"),
                        "original": original,
                        "revised": revised,
                        "ops": ops,
                        "deleted": [o.get("text") for o in ops if o.get("op") == "delete"],
                        "inserted": [o.get("text") for o in ops if o.get("op") == "insert"],
                        "note": note,
                        "score": score,
                    }
                )

        return {
            "stats": {
                "blocks": len(raw_blocks),
                "changed": changed_count,
                "annotated": annotated,
                "scored": scored,
                "sft": sft_count,
            },
            "full": {
                "schema": "scripttrace.v1",
                "id": data["id"],
                "title": data.get("title"),
                "source": data.get("source"),
                "exported_at": exported_at,
                "instruction": data.get("instruction", DEFAULT_INSTRUCTION),
                "blocks": full_blocks,
                "sft": sft_rows,
            },
            "sft": sft_rows,
            "trace": {
                "schema": "scripttrace.trace.v1",
                "id": data["id"],
                "title": data.get("title"),
                "source": data.get("source"),
                "exported_at": exported_at,
                "changed_count": changed_count,
                "traces": traces,
            },
        }

    @staticmethod
    def _write(path: Path, data: dict) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_sft(project: dict, block: dict) -> dict | None:
    if not block.get("changed"):
        return None
    meta = []
    if block.get("episode"):
        meta.append(f"第{block['episode']}集")
    if block.get("scene"):
        meta.append(f"场次 {block['scene']}")
    if block.get("speaker"):
        meta.append(f"角色 {block['speaker']}")
    header = " ".join(meta)
    original = block["original"]
    return {
        "instruction": project.get("instruction") or DEFAULT_INSTRUCTION,
        "input": f"{header}\n【原文台词】\n{original}".strip(),
        "output": block["revised"],
        "block_id": block["id"],
        "kind": block.get("kind"),
        "speaker": block.get("speaker"),
        "episode": block.get("episode"),
        "scene": block.get("scene"),
        "note": block.get("note") or "",
        "score": block.get("score"),
    }


def _clamp_score(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    if n < 1 or n > 5:
        return None
    return n
