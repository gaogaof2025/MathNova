import asyncio
import json
import logging
from contextlib import asynccontextmanager, nullcontext

from fastapi import FastAPI

from server.infrastructure.config.settings import settings
from server.interfaces.websocket.protocol import control_event
from server.modules.quota.management import QuotaManagementService
from server.modules.quota.notifications import (
    DEFAULT_QUOTA_SNAPSHOT_CHANNEL,
    QuotaSnapshotRedisPublisher,
)
from server.modules.quota.operations import QuotaOperationsService
from server.modules.quota.service import QuotaService
from server.modules.sessions.service import (
    DatabaseSessionService,
    local_session_service,
)
from server.modules.sessions.summary import summary_sweep_loop

logger = logging.getLogger(__name__)


def build_lifespan(gateway_factory, auth_injected, database_auth, hub):
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        gateway = gateway_factory()
        redis_client = getattr(getattr(gateway, "dispatcher", None), "client", None)
        if redis_client is None:
            redis_client = getattr(
                getattr(getattr(gateway, "dispatcher", None), "_transport", None), "client", None
            )
        database_auth.set_redis_client(redis_client)
        # Tests and embedded callers may inject lightweight quota readers on
        # app.state before entering the lifespan.  Preserve those doubles in
        # auth-injected mode while keeping production startup responsible for
        # constructing the real persistence-backed services.
        injected_usage_reader = getattr(app.state, "quota_usage_reader", None)
        injected_quota_read_service = getattr(app.state, "quota_read_service", None)
        usage_reporter = None
        usage_reader = None
        quota_read_service = None
        quota_management = None
        quota_operations = None
        owns_quota_read_service = False
        if (
            not auth_injected
            and gateway.authorization_session_factory is not None
            and gateway.sessions is local_session_service
        ):
            gateway.sessions = DatabaseSessionService(gateway.authorization_session_factory)
        app.state.gateway = gateway
        await gateway.start()
        if not auth_injected:
            from server.runtime.tools.vision.config import get_vision_config
            from server.runtime.tools.vision.contracts import VisionError
            from server.runtime.tools.vision.ocr import preload_ocr

            vision = get_vision_config()
            if vision.enabled and vision.ocr.provider == "rapidocr":
                try:
                    await asyncio.to_thread(preload_ocr)
                except VisionError:
                    logger.warning("ocr_preload_failed")
        from server.modules.quota.bootstrap import (
            configure_usage_reporter,
            shutdown_usage_reporter,
        )
        from server.modules.quota.usage import UsageReadService

        database_url = settings.NLP_AGENT_DATABASE_URL.strip()
        if not auth_injected:
            usage_reporter = configure_usage_reporter(
                database_url,
                required=True,
                quota_enforcement=settings.quota_enforcement_enabled,
            )
            if getattr(gateway, "authorization_session_factory", None) is not None:
                quota_read_service = getattr(gateway, "quota_service", None)
                if quota_read_service is None:
                    quota_read_service = QuotaService(database_url)
                    owns_quota_read_service = True
                # Phase 3 management and user snapshots must fail startup if
                # the new management tables were not migrated.
                quota_read_service.verify_schema()
                quota_management = QuotaManagementService(quota_read_service.engine)
                quota_operations = QuotaOperationsService(quota_read_service.engine)
                usage_reader = UsageReadService(
                    database_url,
                    quota_enforcement=True,
                )
        elif auth_injected:
            usage_reader = injected_usage_reader
            quota_read_service = injected_quota_read_service
        app.state.quota_usage_reporter = usage_reporter
        app.state.quota_usage_reader = usage_reader
        app.state.quota_read_service = quota_read_service
        app.state.quota_management = quota_management
        app.state.quota_operations = quota_operations
        redis_client = getattr(getattr(gateway, "dispatcher", None), "client", None)
        authorization_channel = str(
            settings.gateway_runtime.get("redis_authorization_channel", "nlp-agent:authorization")
        )
        quota_snapshot_channel = str(
            settings.gateway_runtime.get("redis_quota_snapshot_channel", DEFAULT_QUOTA_SNAPSHOT_CHANNEL)
        )
        app.state.quota_snapshot_channel = quota_snapshot_channel
        app.state.quota_snapshot_redis = redis_client
        dispatcher_config = getattr(getattr(gateway, "dispatcher", None), "config", None)
        redis_url = str(settings.gateway_runtime.get("redis_url") or getattr(dispatcher_config, "url", ""))
        quota_snapshot_publisher = (
            QuotaSnapshotRedisPublisher(
                redis_url,
                channel=quota_snapshot_channel,
            )
            if redis_client is not None
            else None
        )
        if quota_snapshot_publisher is not None:
            if quota_read_service is not None:
                quota_read_service.set_snapshot_notifier(quota_snapshot_publisher)
            if usage_reporter is not None:
                usage_reporter.set_snapshot_notifier(quota_snapshot_publisher)

        async def consume_authorization_changes() -> None:
            if redis_client is None:
                return
            pubsub = redis_client.pubsub()
            try:
                await pubsub.subscribe(authorization_channel)
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    try:
                        payload = json.loads(message.get("data") or "{}")
                        user_id = str(payload["user_id"])
                    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                        continue
                    await hub.close_user(user_id, reason="authorization changed")
            except asyncio.CancelledError:
                raise
            finally:
                await pubsub.unsubscribe(authorization_channel)
                await pubsub.aclose()

        authorization_listener = (
            asyncio.create_task(consume_authorization_changes(), name="authorization-invalidation-listener")
            if redis_client is not None
            else None
        )

        async def consume_quota_snapshot_changes() -> None:
            if redis_client is None:
                return
            pubsub = redis_client.pubsub()
            try:
                await pubsub.subscribe(quota_snapshot_channel)
                async for message in pubsub.listen():
                    if message.get("type") != "message":
                        continue
                    try:
                        payload = json.loads(message.get("data") or "{}")
                        owner_type = payload.get("owner_type")
                        owner_id = payload.get("owner_id")
                        if owner_type not in {None, "user", "workspace"}:
                            continue
                        if owner_type is not None and not isinstance(owner_id, str):
                            continue
                    except (TypeError, ValueError, json.JSONDecodeError):
                        continue
                    event = control_event(
                        "usage.snapshot",
                        payload={
                            "owner_type": owner_type,
                            "owner_id": owner_id,
                            "refresh_required": True,
                        },
                    )
                    if owner_type == "user" and owner_id:
                        await hub.broadcast(event, user_id=owner_id)
                    elif owner_type == "workspace" and owner_id:
                        await hub.broadcast(event, workspace_id=owner_id)
                    else:
                        await hub.broadcast(event)
            except asyncio.CancelledError:
                raise
            finally:
                await pubsub.unsubscribe(quota_snapshot_channel)
                await pubsub.aclose()

        quota_snapshot_listener = (
            asyncio.create_task(
                consume_quota_snapshot_changes(),
                name="quota-snapshot-listener",
            )
            if redis_client is not None
            else None
        )

        async def run_summary_sweep() -> None:
            # Durable backfill for titles lost to a restart; the lease claim in
            # ``generate_and_store_summary`` deduplicates it against the Worker.
            await summary_sweep_loop(gateway.authorization_session_factory)

        summary_sweeper = (
            asyncio.create_task(run_summary_sweep(), name="session-summary-sweep")
            if gateway.authorization_session_factory is not None
            else None
        )
        from server.modules.personalization.service import run as run_personalization
        personalization = (asyncio.create_task(run_personalization(redis_client), name="personalization")
                           if gateway.authorization_session_factory is not None else None)
        from server.modules.documents.runtime import document_storage_lifespan

        try:
            async with document_storage_lifespan(app, settings, gateway.authorization_session_factory):
                yield
        finally:
            if personalization is not None:
                personalization.cancel()
                await asyncio.gather(personalization, return_exceptions=True)
            if summary_sweeper is not None:
                summary_sweeper.cancel()
                await asyncio.gather(summary_sweeper, return_exceptions=True)
            if authorization_listener is not None:
                authorization_listener.cancel()
                await asyncio.gather(authorization_listener, return_exceptions=True)
            if quota_snapshot_listener is not None:
                quota_snapshot_listener.cancel()
                await asyncio.gather(quota_snapshot_listener, return_exceptions=True)
            if quota_snapshot_publisher is not None:
                quota_snapshot_publisher.close()
            from server.runtime.tools.academic.service import (
                close_academic_search_service,
            )

            await close_academic_search_service()
            await gateway.begin_shutdown()
            await hub.close()
            await gateway.close()
            shutdown_usage_reporter(usage_reporter)
            if usage_reader is not None:
                close_usage_reader = getattr(usage_reader, "close", None)
                if close_usage_reader is not None:
                    close_usage_reader()
            if owns_quota_read_service and quota_read_service is not None:
                quota_read_service.close()
            if quota_operations is not None:
                quota_operations.close()

    @asynccontextmanager
    async def traced_lifespan(app: FastAPI):
        from server.infrastructure.observability.tracing import web_langsmith

        tracing_scope = nullcontext() if auth_injected else web_langsmith(settings)
        async with tracing_scope, lifespan(app):
            yield

    return traced_lifespan
