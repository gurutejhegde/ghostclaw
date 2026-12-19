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
    parser.add_argument(
        "--with-kairo",
        action="store_true",
        help="Enable and auto-start local Kairo voice server alongside GhostClaw",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("version", help="Print GhostClaw version")
    sub.add_parser("config", help="Print resolved local configuration")
    sub.add_parser("doctor", help="Check LLM and optional Kairo voice connectivity")
    sub.add_parser("mcp", help="Run the GhostClaw MCP server over stdio")
    serve_p = sub.add_parser("serve", help="Run the GhostClaw FastAPI server")
    serve_p.add_argument("--host", default=None, help="Bind host (default 127.0.0.1)")
    serve_p.add_argument("--port", type=int, default=None, help="Bind port (default 8420)")
    serve_p.add_argument(
        "--with-kairo",
        action="store_true",
        help="Enable and auto-start local Kairo voice server alongside GhostClaw",
    )

    chat_p = sub.add_parser("chat", help="Run GhostClaw as an interactive CLI assistant")
    chat_p.add_argument("--project", default="proj_gc", help="Active project scope ID")
    chat_p.add_argument(
        "--mode",
        default="auto",
        choices=["auto", "onboard", "reason", "recover", "proactive", "chat"],
        help="Routing mode",
    )
    chat_p.add_argument("--once", default=None, help="Send a single message and exit")
    chat_p.add_argument(
        "--with-kairo",
        action="store_true",
        help="Auto-start local Kairo voice server for this session",
    )

    voice_p = sub.add_parser("voice", help="Run a voice assistant turn via Kairo")
    voice_p.add_argument("--project", default="proj_gc", help="Active project scope ID")
    voice_p.add_argument(
        "--mode",
        default="auto",
        choices=["auto", "onboard", "reason", "recover", "proactive", "chat"],
        help="Routing mode",
    )
    voice_p.add_argument("--audio-file", default=None, help="Optional WAV file instead of mic")
    voice_p.add_argument("--seconds", type=int, default=5, help="Mic recording duration (seconds)")
    voice_p.add_argument("--loop", action="store_true", help="Keep listening continuously")
    voice_p.add_argument(
        "--with-kairo",
        action="store_true",
        help="Enable and auto-start local Kairo voice server",
    )

    args = parser.parse_args(argv)
    if args.command == "version":
        print(f"ghostclaw {__version__}")
        return 0
    if args.command == "doctor":
        import asyncio

        from ghostclaw.llm import LLMProviderError, build_llm_client
        from ghostclaw.voice.kairo_bridge import KairoVoiceBridge

        async def _check() -> int:
            settings = get_settings()
            print(f"llm_provider={settings.llm_provider}")
            try:
                llm = build_llm_client(settings)
                ok = await llm.health_check()
                print(f"llm_healthy={ok}")
            except LLMProviderError as exc:
                print(f"llm_healthy=False ({exc})")
            kairo = KairoVoiceBridge(
                base_url=settings.kairo_base_url,
                enabled=settings.kairo_enabled,
            )
            print(f"kairo_enabled={settings.kairo_enabled}")
            print(f"kairo_healthy={await kairo.health_check()}")
            return 0

        return asyncio.run(_check())
    if args.command == "serve":
        import uvicorn

        from ghostclaw.api.app import create_app

        settings = get_settings()
        if args.with_kairo:
            settings.kairo_enabled = True
        host = args.host or settings.host
        port = args.port or settings.port
        uvicorn.run(create_app(settings), host=host, port=port)
        return 0
    if args.command == "chat":
        import asyncio

        from ghostclaw.cli_assistant import run_chat_loop

        settings = get_settings()
        if args.with_kairo:
            settings.kairo_enabled = True
        return asyncio.run(
            run_chat_loop(
                project_id=args.project,
                mode=args.mode,
                once=args.once,
                settings=settings,
            )
        )
    if args.command == "voice":
        import asyncio
        from pathlib import Path

        from ghostclaw.cli_assistant import run_voice_turn

        settings = get_settings()
        if args.with_kairo:
            settings.kairo_enabled = True
        return asyncio.run(
            run_voice_turn(
                project_id=args.project,
                mode=args.mode,
                audio_file=Path(args.audio_file) if args.audio_file else None,
                record_seconds=args.seconds,
                loop=args.loop,
                settings=settings,
            )
        )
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

    if args.command is None:
        import asyncio

        from ghostclaw.cli_assistant import run_chat_loop

        settings = get_settings()
        if args.with_kairo:
            settings.kairo_enabled = True
        return asyncio.run(run_chat_loop(settings=settings))

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
