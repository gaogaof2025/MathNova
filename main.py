"""CLI adapter for the lifecycle-owning Backend Gateway Core."""

from __future__ import annotations

import asyncio
import sys

from server.interfaces.cli.banner import print_startup_banner
from server.interfaces.cli.commands import bootstrap_developer, check_config as check_config, main


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "chat"
    _banner_kind = {
        "serve": "serve", "web": "serve",
        "worker": "worker",
        "chat": "chat", "--chat": "chat", "-c": "chat",
    }.get(command)
    if _banner_kind is not None:
        print_startup_banner(_banner_kind)
    if command in {"serve", "web"}:
        from server.interfaces.http.__main__ import run

        run()
    elif command == "worker":
        from server.application.worker.runtime import run_worker

        asyncio.run(run_worker())
    elif command in {"bootstrap-developer", "bootstrap_developer"}:
        asyncio.run(bootstrap_developer())
    elif command in {"bootstrap-db", "bootstrap_db"}:
        from scripts.bootstrap_database import run

        run()
    elif command == "bootstrap-documents":
        from server.infrastructure.config.settings import settings
        from server.modules.documents.repository import DocumentMigrationError, migrate

        dsn = settings.NLP_AGENT_RAG_DATABASE_URL.get_secret_value().strip()
        if not dsn:
            raise SystemExit("请先在 .env 中配置 NLP_AGENT_RAG_DATABASE_URL")
        try:
            migrate(dsn)
        except DocumentMigrationError as error:
            raise SystemExit(f"学习文档数据库初始化失败。{error}") from None
        print("学习文档 PostgreSQL 表结构已就绪。")
    elif command in {"chat", "--chat", "-c"}:
        asyncio.run(main())
    else:
        print(
            "Usage: python main.py "
            "[chat|serve|worker|bootstrap-developer|bootstrap-db|bootstrap-documents]"
        )
        raise SystemExit(2)
