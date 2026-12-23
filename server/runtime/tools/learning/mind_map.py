"""Coordinator tool for generating an authenticated PNG study artifact."""

import asyncio
import logging
from typing import Literal
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from server.infrastructure.config.settings import settings
from server.modules.sessions.context import SessionContext
from server.modules.mind_maps.service import MindMapGenerator, MindMapRequest, PageRange
from server.modules.mind_maps.render import MissingMindMapFont
from server.modules.mind_maps.storage import MindMapGone, MindMapStorage
from server.modules.retrieval.retrieval import Retrieval, search_repository
from server.modules.documents.object_store import S3DocumentStore


TOOL_NAME = "generate_mind_map"
logger = logging.getLogger(__name__)


@tool(TOOL_NAME, args_schema=MindMapRequest)
async def generate_mind_map(
    config: RunnableConfig, scope: Literal["chapter", "topic"], chapter: str | None = None,
    topic: str | None = None, document_title: str | None = None, document_id: UUID | None = None,
    page_range: PageRange | None = None, textbook_only: bool = False,
) -> dict:
    """生成章节或单个知识点的高清思维导图。整章或限定章节时须由学生先确认教材，即使只有一本也不能代选。
    单个知识点可直接检索已入库教材，资料不足自动查询公开网页。学生明确要求只用教材时设置 textbook_only。
    选书或选章节后继续原请求。成功时简短说明已生成，服务器会附上真实预览、出处及 PNG 下载入口。
    """
    dsn = settings.NLP_AGENT_RAG_DATABASE_URL.get_secret_value().strip()
    turn_id = config.get("configurable", {}).get("turn_id")
    if not dsn or not settings.NLP_AGENT_RAG_RETRIEVAL_ENABLED or not turn_id:
        return {"status": "unavailable", "message": "教材导图暂时不可用。"}
    context = SessionContext.from_config(config, require=True)
    request = MindMapRequest(
        scope=scope, chapter=chapter, topic=topic, document_title=document_title,
        document_id=document_id, page_range=page_range, textbook_only=textbook_only,
    )
    store = S3DocumentStore.from_settings(settings)
    try:
        repository = search_repository(dsn)
        storage = MindMapStorage(repository.engine, store, settings.NLP_AGENT_RUSTFS_BUCKET)
        async with asyncio.timeout(80):
            return await MindMapGenerator(repository, Retrieval(repository, settings), storage).generate(
                request, context, turn_id,
            )
    except (MindMapGone, MissingMindMapFont) as error:
        return {"status": "unavailable", "message": str(error)}
    except Exception as error:
        logger.warning("Mind map generation unavailable (%s)", type(error).__name__)
        return {"status": "unavailable", "message": "这次导图没能生成，请稍后重试或缩小范围。"}
    finally:
        await asyncio.to_thread(store.close)
