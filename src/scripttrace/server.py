from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from scripttrace.diff import iter_ops
from scripttrace.store import ProjectStore, default_root

STATIC_DIR = Path(__file__).resolve().parent / "static"


def get_store() -> ProjectStore:
    home = os.environ.get("SCRIPTTRACE_HOME")
    return ProjectStore(Path(home) if home else default_root())


def attachment_headers(filename: str, fallback: str) -> dict[str, str]:
    """Build a latin-1-safe Content-Disposition so Chinese titles can download."""
    safe = (
        filename.replace("\\", "_")
        .replace("/", "_")
        .replace('"', "")
        .replace("\r", "")
        .replace("\n", "")
    )
    ascii_name = "".join(ch if 32 <= ord(ch) < 127 else "_" for ch in safe)
    ascii_name = ascii_name.strip("._") or fallback
    return {
        "Content-Disposition": (
            f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(safe, safe="._-")}'
        )
    }


app = FastAPI(title="scripttrace", version="0.1.1")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class SaveBody(BaseModel):
    title: str | None = None
    blocks: list[dict] = Field(default_factory=list)


class RenameBody(BaseModel):
    title: str


class DiffBody(BaseModel):
    original: str
    revised: str


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/projects")
def list_projects() -> list[dict]:
    return get_store().list_projects()


@app.post("/api/projects")
async def create_project(file: UploadFile = File(...)) -> JSONResponse:
    name = file.filename or "upload.md"
    suffix = Path(name).suffix.lower()
    if suffix not in {".md", ".markdown", ".txt", ".docx", ".fountain"}:
        raise HTTPException(400, "请上传 .md / .txt / .docx")
    raw = await file.read()
    if len(raw) > 20 * 1024 * 1024:
        raise HTTPException(400, "文件超过 20MB")
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)
    try:
        data = get_store().create_from_file(tmp_path, name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"导入失败：{exc}") from exc
    finally:
        tmp_path.unlink(missing_ok=True)
    return JSONResponse(data)


@app.get("/api/projects/{project_id}")
def get_project(project_id: str) -> dict:
    try:
        return get_store().get(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "项目不存在") from exc


@app.put("/api/projects/{project_id}")
def save_project(project_id: str, body: SaveBody) -> dict:
    try:
        return get_store().save_blocks(project_id, body.blocks, title=body.title)
    except FileNotFoundError as exc:
        raise HTTPException(404, "项目不存在") from exc


@app.patch("/api/projects/{project_id}")
def rename_project(project_id: str, body: RenameBody) -> dict:
    try:
        return get_store().rename(project_id, body.title)
    except FileNotFoundError as exc:
        raise HTTPException(404, "项目不存在") from exc


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str) -> dict:
    try:
        get_store().delete(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "项目不存在") from exc
    return {"ok": True}


@app.post("/api/diff")
def diff_text(body: DiffBody) -> dict:
    return {"ops": iter_ops(body.original, body.revised)}


@app.get("/api/projects/{project_id}/export.json")
def export_json(project_id: str) -> JSONResponse:
    try:
        payload = get_store().export_payload(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "项目不存在") from exc
    filename = f"{payload.get('title') or project_id}.scripttrace.json"
    return JSONResponse(
        payload,
        headers=attachment_headers(filename, f"{project_id}.scripttrace.json"),
    )


@app.get("/api/projects/{project_id}/export.sft.jsonl")
def export_sft(project_id: str) -> PlainTextResponse:
    try:
        payload = get_store().export_payload(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "项目不存在") from exc
    lines = [json.dumps(row, ensure_ascii=False) for row in payload.get("sft") or []]
    filename = f"{payload.get('title') or project_id}.sft.jsonl"
    return PlainTextResponse(
        "\n".join(lines) + ("\n" if lines else ""),
        media_type="application/jsonl; charset=utf-8",
        headers=attachment_headers(filename, f"{project_id}.sft.jsonl"),
    )


@app.get("/api/projects/{project_id}/export.trace.json")
def export_trace(project_id: str) -> JSONResponse:
    try:
        payload = get_store().export_trace(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "项目不存在") from exc
    filename = f"{payload.get('title') or project_id}.trace.json"
    return JSONResponse(
        payload,
        headers=attachment_headers(filename, f"{project_id}.trace.json"),
    )


@app.get("/api/projects/{project_id}/preview")
def preview_project(project_id: str) -> dict:
    try:
        return get_store().preview_payload(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, "项目不存在") from exc
