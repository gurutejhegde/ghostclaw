"""Minimal CLI entrypoint for GhostClaw."""

import argparse
import sys

from ghostclaw import __version__
from ghostclaw.config import get_settings


def main(argv: list[str] | None = None) -> int:
    """Run the GhostClaw CLI."""
    parser = argparse.ArgumentParser(
        prog="ghostclaw",
        description="GhostClaw — Local-first Personal Cognitive Agent",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("version", help="Print GhostClaw version")
    sub.add_parser("config", help="Print resolved local configuration")
    sub.add_parser("mcp", help="Run the GhostClaw MCP server over stdio")
    serve_p = sub.add_parser("serve", help="Run the GhostClaw FastAPI server")
    serve_p.add_argument("--host", default=None, help="Bind host (default 127.0.0.1)")
    serve_p.add_argument("--port", type=int, default=None, help="Bind port (default 8420)")

    args = parser.parse_args(argv)
    if args.command == "version":
        print(f"ghostclaw {__version__}")
        return 0
    if args.command == "serve":
        import uvicorn

        from ghostclaw.api.app import create_app

        settings = get_settings()
        host = args.host or settings.host
        port = args.port or settings.port
        uvicorn.run(create_app(settings), host=host, port=port)
        return 0
    if args.command == "mcp":
        from ghostclaw.mcp.server import main as mcp_main

        mcp_main()
        return 0
    if args.command == "config":
        settings = get_settings()
        print(f"data_dir={settings.data_dir}")
        print(f"db_path={settings.db_path}")
        print(f"llm_provider={settings.llm_provider} ({settings.ollama_model})")
        print(f"observation_mode={settings.observation_mode}")
        print(f"kairo_enabled={settings.kairo_enabled} ({settings.kairo_base_url})")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
