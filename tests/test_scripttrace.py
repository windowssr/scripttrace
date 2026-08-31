from pathlib import Path

from scripttrace.diff import iter_ops
from scripttrace.parse import parse_screenplay
from scripttrace.store import ProjectStore

SAMPLE = """# 示例短剧

## 第3集

场景：地下车库 夜

**林深**
此事我已知晓，你不必再解释。

苏晚：我只是希望你能理解我的难处。

△ 车灯扫过水泥柱。
"""


def test_parse_speaker_and_dialogue():
    blocks = parse_screenplay(SAMPLE)
    kinds = [b["kind"] for b in blocks]
    assert "episode" in kinds
    dialogues = [b for b in blocks if b["kind"] == "dialogue"]
    assert len(dialogues) >= 2
    assert dialogues[0]["speaker"] == "林深"
    assert "已知晓" in dialogues[0]["original"]
    assert dialogues[1]["speaker"] == "苏晚"


def test_parse_cn_slugline_and_parenthetical_speaker():
    text = "第1集\n1-1 谢氏影视发布厅 内 日\n孟若曦（哽咽）：各位，我不想闹大。\n"
    blocks = parse_screenplay(text)
    kinds = [b["kind"] for b in blocks]
    assert kinds == ["episode", "scene", "dialogue"]
    assert blocks[1]["scene"] == "1-1"
    assert blocks[2]["speaker"] == "孟若曦（哽咽）"
    assert blocks[2]["original"].startswith("各位")


def test_html_docx_extracts_pre(tmp_path: Path):
    from scripttrace.parse import load_text

    html = (
        "<html><body><pre>第1集\n1-1 客厅 内 日\n"
        "温知夏（急）：不是我发的。</pre></body></html>"
    )
    path = tmp_path / "fake.docx"
    path.write_text(html, encoding="utf-8")
    text = load_text(path)
    assert "不是我发的" in text
    kinds = [b["kind"] for b in parse_screenplay(text)]
    assert "episode" in kinds
    assert "scene" in kinds
    assert "dialogue" in kinds


def test_diff_replace():
    ops = iter_ops("此事我已知晓", "我知道了")
    tags = [o["op"] for o in ops]
    assert "delete" in tags
    assert "insert" in tags


def test_store_roundtrip(tmp_path: Path):
    sample = tmp_path / "a.md"
    sample.write_text(SAMPLE, encoding="utf-8")
    store = ProjectStore(tmp_path / "projects")
    created = store.create_from_file(sample, "a.md")
    block = next(b for b in created["blocks"] if b["kind"] == "dialogue")
    store.save_blocks(created["id"], [{"id": block["id"], "revised": "我知道了。别解释。"}])
    payload = store.export_payload(created["id"])
    changed = [b for b in payload["blocks"] if b["changed"]]
    assert changed
    assert payload["sft"]
    assert payload["sft"][0]["output"] == "我知道了。别解释。"


def _make_store(tmp_path: Path, filename: str = "我的剧本.md") -> tuple[ProjectStore, dict]:
    sample = tmp_path / filename
    sample.write_text(SAMPLE, encoding="utf-8")
    store = ProjectStore(tmp_path / "projects")
    created = store.create_from_file(sample, filename)
    return store, created


def test_default_title_is_imported_filename_stem(tmp_path: Path):
    store, created = _make_store(tmp_path, "我的剧本.md")
    assert created["title"] == "我的剧本"
    listed = store.list_projects()
    assert listed[0]["title"] == "我的剧本"
    assert listed[0]["source_filename"] == "我的剧本.md"


def test_original_text_is_immutable(tmp_path: Path):
    store, created = _make_store(tmp_path)
    block = next(b for b in created["blocks"] if b["kind"] == "dialogue")
    original = block["original"]
    kind = block["kind"]
    store.save_blocks(
        created["id"],
        [
            {
                "id": block["id"],
                "original": "试图改原文",
                "revised": "新稿",
                "kind": "other",
            }
        ],
    )
    saved = next(b for b in store.get(created["id"])["blocks"] if b["id"] == block["id"])
    assert saved["original"] == original
    assert saved["revised"] == "新稿"
    assert saved["kind"] == kind
    original_file = tmp_path / "projects" / created["id"] / "original.md"
    assert original_file.read_text(encoding="utf-8") == SAMPLE


def test_partial_save_keeps_all_blocks(tmp_path: Path):
    store, created = _make_store(tmp_path)
    block = next(b for b in created["blocks"] if b["kind"] == "dialogue")
    n = len(created["blocks"])
    store.save_blocks(created["id"], [{"id": block["id"], "revised": "短句。"}])
    assert len(store.get(created["id"])["blocks"]) == n


def test_rename_project(tmp_path: Path):
    store, created = _make_store(tmp_path, "我的剧本.md")
    store.rename(created["id"], "  车库对戏  ")
    assert store.get(created["id"])["title"] == "车库对戏"
    store.rename(created["id"], "   ")
    assert store.get(created["id"])["title"] == "我的剧本"


def test_note_and_score_saved(tmp_path: Path):
    store, created = _make_store(tmp_path)
    block = next(b for b in created["blocks"] if b["kind"] == "dialogue")
    original = block["original"]
    store.save_blocks(
        created["id"],
        [
            {
                "id": block["id"],
                "original": "hack",
                "revised": "我知道了。",
                "note": "太文言，改口语",
                "score": 4,
            }
        ],
    )
    saved = next(b for b in store.get(created["id"])["blocks"] if b["id"] == block["id"])
    assert saved["original"] == original
    assert saved["note"] == "太文言，改口语"
    assert saved["score"] == 4
    store.save_blocks(created["id"], [{"id": block["id"], "score": 9}])
    saved = next(b for b in store.get(created["id"])["blocks"] if b["id"] == block["id"])
    assert saved["score"] is None


def test_export_trace_and_preview(tmp_path: Path):
    store, created = _make_store(tmp_path)
    block = next(b for b in created["blocks"] if b["kind"] == "dialogue")
    store.save_blocks(
        created["id"],
        [{"id": block["id"], "revised": "短。", "note": "更口语", "score": 5}],
    )
    trace = store.export_trace(created["id"])
    assert trace["schema"] == "scripttrace.trace.v1"
    assert trace["changed_count"] >= 1
    item = trace["traces"][0]
    assert item["original"] != item["revised"]
    assert item["deleted"]
    assert item["inserted"]
    assert item["note"] == "更口语"
    assert item["score"] == 5
    preview = store.preview_payload(created["id"])
    assert preview["stats"]["annotated"] == 1
    assert preview["stats"]["scored"] == 1
    assert preview["sft"][0]["note"] == "更口语"


def test_delete_project(tmp_path: Path):
    store, created = _make_store(tmp_path, "我的剧本.md")
    dest = tmp_path / "projects" / created["id"]
    assert dest.is_dir()
    store.delete(created["id"])
    assert not dest.exists()
    try:
        store.get(created["id"])
        raise AssertionError("deleted project should be gone")
    except FileNotFoundError:
        pass


def test_cli_help_mentions_port(capsys):
    import pytest

    from scripttrace.cli import main

    with pytest.raises(SystemExit) as ei:
        main(["--help"])
    assert ei.value.code == 0
    top = capsys.readouterr().out
    assert "serve" in top
    assert "--port" in top
    assert "9000" in top

    with pytest.raises(SystemExit) as ei:
        main(["serve", "--help"])
    assert ei.value.code == 0
    text = capsys.readouterr().out
    assert "-p" in text
    assert "--port" in text
    assert "8765" in text
    assert "--data-dir" in text
    assert "--host" in text


def test_cli_parses_port():
    from scripttrace.cli import build_parser

    args = build_parser().parse_args(["serve", "--port", "9000"])
    assert args.port == 9000
    args = build_parser().parse_args(["serve", "-p", "8080"])
    assert args.port == 8080


def test_cli_rejects_bad_port():
    import pytest

    from scripttrace.cli import build_parser

    with pytest.raises(SystemExit):
        build_parser().parse_args(["serve", "--port", "99999"])
    with pytest.raises(SystemExit):
        build_parser().parse_args(["serve", "--port", "abc"])


def test_load_text_gbk(tmp_path: Path):
    from scripttrace.parse import load_text

    path = tmp_path / "gbk.txt"
    path.write_bytes("林深：此事我已知晓。".encode("gb18030"))
    assert "林深" in load_text(path)


def test_attachment_headers_latin1_with_chinese_title():
    from scripttrace.server import attachment_headers

    headers = attachment_headers("我的剧本.scripttrace.json", "export.scripttrace.json")
    value = headers["Content-Disposition"]
    value.encode("latin-1")
    assert "filename*=UTF-8''" in value
    assert "export.scripttrace.json" in value or "scripttrace.json" in value


def test_export_json_chinese_title(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from scripttrace.server import app

    root = tmp_path / "projects"
    monkeypatch.setenv("SCRIPTTRACE_HOME", str(root))
    sample = tmp_path / "我的剧本.md"
    sample.write_text(SAMPLE, encoding="utf-8")
    store = ProjectStore(root)
    created = store.create_from_file(sample, "我的剧本.md")
    client = TestClient(app)
    res = client.get(f"/api/projects/{created['id']}/export.json")
    assert res.status_code == 200
    assert "attachment" in res.headers["content-disposition"]
    assert "filename*=UTF-8''" in res.headers["content-disposition"]
    assert res.json()["title"] == "我的剧本"

    res2 = client.get(f"/api/projects/{created['id']}/export.sft.jsonl")
    assert res2.status_code == 200
    assert "filename*=UTF-8''" in res2.headers["content-disposition"]
