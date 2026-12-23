from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.security import APIKeyCookie
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from server.application.gateway.service import BackendGateway
from server.infrastructure.config.paths import PROJECT_ROOT
from server.infrastructure.config.settings import settings
from server.interfaces.http.dependencies.session import build_dependencies
from server.interfaces.http.errors import register_errors
from server.interfaces.http.lifespan import build_lifespan
from server.interfaces.http.middleware.requests import register_requests
from server.interfaces.http.routes.auth import register_auth
from server.interfaces.http.routes.chat import register_chat
from server.interfaces.http.routes.developer import register_developer
from server.interfaces.http.routes.feedback import register_feedback
from server.interfaces.http.routes.health import register_health
from server.interfaces.http.routes.learning import register_learning
from server.interfaces.http.routes.permissions import register_permissions
from server.interfaces.http.routes.protocol import register_protocol
from server.interfaces.http.routes.quota import register_quota
from server.interfaces.http.routes.realtime import register_realtime
from server.interfaces.http.routes.release_notes import register_release_notes
from server.interfaces.http.routes.sessions import register_sessions
from server.interfaces.http.routes.settings import register_settings
from server.interfaces.websocket.endpoint import WebSocketHub
from server.modules.auth.service import DatabaseSessionAuth
from server.modules.auth.sessions import SameOriginSessionAuth

GatewayFactory = Callable[[], BackendGateway]


class SpaStaticFiles(StaticFiles):
    """Serve the SPA shell only for browser navigations.

    A blanket fallback turns missing API responses and broken JavaScript
    assets into an HTML ``200`` response.  Browsers then report a misleading
    JSON/parse error and operational probes can no longer distinguish a real
    404.  Restricting the fallback to HTML GET/HEAD navigations keeps the
    BrowserRouter deep-link fix while preserving normal HTTP semantics.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        directory = kwargs.get("directory")
        if directory is None and args:
            directory = args[0]
        self._spa_index = Path(directory) / "index.html"

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as error:
            headers = {key.lower(): value for key, value in scope.get("headers", [])}
            accept = headers.get(b"accept", b"").decode("latin-1")
            normalized_path = str(scope.get("path", path)).lstrip("/").lower()
            is_navigation = (
                scope.get("method") in {"GET", "HEAD"}
                and "text/html" in accept.lower()
                and normalized_path not in {"api", "ws"}
                and not normalized_path.startswith("api/")
                and not normalized_path.startswith("ws/")
                and not normalized_path.startswith("assets/")
                and not normalized_path.startswith("static/")
                and Path(normalized_path).suffix.lower()
                not in {
                    ".7z",
                    ".avif",
                    ".css",
                    ".csv",
                    ".gif",
                    ".gz",
                    ".ico",
                    ".jpeg",
                    ".jpg",
                    ".js",
                    ".json",
                    ".map",
                    ".pdf",
                    ".png",
                    ".svg",
                    ".txt",
                    ".wasm",
                    ".webmanifest",
                    ".webp",
                    ".woff",
                    ".woff2",
                    ".xml",
                    ".zip",
                }
            )
            if error.status_code == 404 and is_navigation and self._spa_index.is_file():
                return await super().get_response("index.html", scope)
            raise


def create_app(
    *,
    gateway_factory: GatewayFactory = BackendGateway,
    auth: SameOriginSessionAuth | None = None,
    allowed_hosts: list[str] | None = None,
) -> FastAPI:
    web_config = settings.web_runtime
    auth_injected = auth is not None
    # The production web plane never reads the legacy fixed-account fields;
    # browser authentication is always backed by ``nlp_sessions`` below.
    auth = auth or SameOriginSessionAuth.from_config(web_config, include_credentials=False)
    database_auth = DatabaseSessionAuth.from_config(web_config)
    cookie_secure = database_auth.secure if not auth_injected else auth.secure
    hub = WebSocketHub(
        max_connections=int(web_config.get("ws_max_connections", 200)),
        max_connections_per_user=int(web_config.get("ws_max_connections_per_user", 10)),
    )
    stream_queue_size = int(settings.gateway_runtime.get("stream_queue_size", 500))
    max_ws_message_bytes = int(web_config.get("max_ws_message_bytes", 1_048_576))
    ws_send_queue_size = int(web_config.get("ws_send_queue_size", 256))
    ws_send_timeout_s = float(web_config.get("ws_send_timeout_s", 10))
    traced_lifespan = build_lifespan(gateway_factory, auth_injected, database_auth, hub)
    app = FastAPI(
        title="NLP Agent Web API",
        version="1.0.0",
        lifespan=traced_lifespan,
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )
    app.state.auth = auth
    app.state.database_auth = database_auth
    app.state.auth_injected = auth_injected
    app.state.hub = hub
    cookie_auth = APIKeyCookie(name=auth.cookie_name, auto_error=False)
    # An explicit allowed_hosts override (tests/local deployments) wins over the
    # config-derived whitelist so the app never depends on a gitignored .env
    # override of NLP_AGENT_WEB_ALLOWED_HOSTS; otherwise fall back to the
    # configured list and finally the loopback default.
    middleware_hosts = (
        allowed_hosts
        if allowed_hosts is not None
        else list(web_config.get("allowed_hosts", ["127.0.0.1", "localhost"]))
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=middleware_hosts)

    register_requests(app, auth, database_auth, web_config, cookie_secure)
    Principal, WriteClaims, account_identity, current_claims, resolve_principal = build_dependencies(
        auth, database_auth, cookie_auth
    )
    register_errors(app)
    register_health(app)
    register_auth(
        app,
        auth,
        database_auth,
        cookie_secure,
        hub,
        WriteClaims,
        account_identity,
        current_claims,
        resolve_principal,
    )
    register_quota(app, hub, Principal, WriteClaims)
    register_permissions(app, hub, Principal, WriteClaims)
    register_sessions(app, hub, Principal, WriteClaims)
    register_chat(app, Principal, WriteClaims)
    register_settings(app, hub, Principal, WriteClaims)
    register_feedback(app, Principal, WriteClaims)
    register_protocol(app, Principal, max_ws_message_bytes, ws_send_queue_size, ws_send_timeout_s)
    register_developer(app, Principal, WriteClaims)
    register_release_notes(app, Principal, WriteClaims)
    register_learning(app, Principal)
    register_realtime(
        app,
        auth,
        database_auth,
        hub,
        resolve_principal,
        max_ws_message_bytes,
        stream_queue_size,
        ws_send_queue_size,
        ws_send_timeout_s,
    )

    # Registered before the SPA static mount so /api routes always win.
    from server.interfaces.http.routes.users import router as user_router
    from server.interfaces.http.routes.workspaces import router as workspace_router

    app.include_router(user_router)
    app.include_router(workspace_router)

    static_dir_value = str(web_config.get("static_dir", "")).strip()
    static_dir = Path(static_dir_value).expanduser() if static_dir_value else None
    if static_dir is not None and not static_dir.is_absolute():
        static_dir = PROJECT_ROOT / static_dir
    # Image upload endpoints (registered before the SPA mount so /api routes win).
    from server.interfaces.http.routes.uploads import router as uploads_router

    app.include_router(uploads_router)
    from server.interfaces.http.routes.documents import router as study_documents_router

    app.include_router(study_documents_router)
    from server.interfaces.http.routes.storage import router as storage_router

    app.include_router(storage_router)

    if static_dir is not None and static_dir.is_dir():
        app.mount("/", SpaStaticFiles(directory=static_dir, html=True), name="webui")
    else:

        @app.get("/", include_in_schema=False)
        async def api_root():
            return {
                "name": "NLP Agent Backend",
                "api": "/api/v1",
                "websocket": "/ws/v1",
                "docs": "/api/docs",
            }

    return app


app = create_app()
