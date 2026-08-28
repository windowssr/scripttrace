from __future__ import annotations

import argparse
import os
from pathlib import Path

import uvicorn

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

_EPILOG = """
示例:
  scripttrace serve
  scripttrace serve --port 9000
  scripttrace serve -p 9000 --data-dir D:\\labels
  scripttrace serve --help
""".strip()


def _port_type(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("端口必须是整数") from exc
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("端口必须在 1–65535")
    return port


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scripttrace",
        description="本地剧本对照标注：上传 Markdown/Word，左右对照改稿并导出 JSON。原文只读。",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="cmd", required=True, metavar="命令")

    serve = sub.add_parser(
        "serve",
        help="启动本地网页（可用 --port 改端口）",
        description="启动本地对照标注网页。默认地址 http://127.0.0.1:8765",
        epilog=(
            "示例:\n"
            "  scripttrace serve\n"
            "  scripttrace serve --port 9000\n"
            "  scripttrace serve -p 9000 --host 0.0.0.0 --data-dir D:\\labels"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    serve.add_argument(
        "--host",
        default=os.environ.get("SCRIPTTRACE_HOST", DEFAULT_HOST),
        help="监听地址，默认 %(default)s（本机）。局域网访问可用 0.0.0.0。"
        "也可用环境变量 SCRIPTTRACE_HOST。",
    )
    serve.add_argument(
        "-p",
        "--port",
        type=_port_type,
        default=_port_type(os.environ.get("SCRIPTTRACE_PORT", str(DEFAULT_PORT))),
        metavar="PORT",
        help="监听端口，默认 %(default)s。例如: scripttrace serve --port 9000。"
        "也可用环境变量 SCRIPTTRACE_PORT。",
    )
    serve.add_argument(
        "--data-dir",
        default=os.environ.get("SCRIPTTRACE_HOME"),
        metavar="DIR",
        help="项目数据目录，默认 ~/.scripttrace/projects。也可用环境变量 SCRIPTTRACE_HOME。",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd == "serve":
        if args.data_dir:
            os.environ["SCRIPTTRACE_HOME"] = str(Path(args.data_dir).expanduser())
        url_host = "127.0.0.1" if args.host in {"0.0.0.0", "::"} else args.host
        print(f"scripttrace 已启动：http://{url_host}:{args.port}", flush=True)
        uvicorn.run(
            "scripttrace.server:app",
            host=args.host,
            port=args.port,
            reload=False,
        )
        return 0
    return 1
