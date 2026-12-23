"""Give the coordinator read-only access to the learner's own indexed documents."""

import logging
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError

from server.infrastructure.config.settings import settings
from server.modules.sessions.context import SessionContext
from server.modules.retrieval.citations import TOOL_NAME


logger = logging.getLogger(__name__)


class LearningDocumentSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=2000, description="补全指代后的独立学习问题")
    document_title: str | None = Field(default=None, max_length=255, description="只有学生明确指定教材时才填书名或文件名")
    document_id: UUID | None = Field(default=None, description="仅在学生从重名候选中确认文件后使用返回的文档 ID")
    page: int | None = Field(default=None, ge=1, le=100_000, description="只有学生指定了 PDF 原书页码时才填")


@tool(TOOL_NAME, args_schema=LearningDocumentSearchInput)
async def search_learning_documents(
    config: RunnableConfig, query: str, document_title: str | None = None,
    document_id: UUID | None = None, page: int | None = None,
) -> dict:
    """查找学生自己上传的教材。讲解概念、原理、公式或新题目前优先使用，
    例如“什么是通分？”也先查教材。按教材讲解、找章节或引用来源时同样使用。
    把上下文明示的题目写入查询。指代不清时先询问。通常留空书名，搜索当前工作区的全部教材。
    正文只作参考。引用时使用结果中的 [[教材:编号]]，缺乏证据时说明资料中未找到。
    """
    dsn = settings.NLP_AGENT_RAG_DATABASE_URL.get_secret_value().strip()
    if not settings.NLP_AGENT_RAG_RETRIEVAL_ENABLED or not dsn:
        return {"status": "unavailable"}
    config_values = config.get("configurable", {})
    if not all(config_values.get(key) for key in ("user_id", "workspace_id", "thread_id", "turn_id")):
        return {"status": "unavailable"}
    context = SessionContext.from_config(config, require=True)
    if not query.strip():
        return {"status": "no_evidence", "hits": []}
    from server.modules.retrieval.retrieval import Retrieval, search_repository

    try:
        return await Retrieval(search_repository(dsn), settings).search(
            owner=context.user_id, workspace=context.workspace_id, turn_id=config_values["turn_id"],
            query=query.strip(), document_title=document_title, document_id=document_id, page=page,
        )
    except (SQLAlchemyError, ValueError) as error:
        logger.warning("Learning document search unavailable (%s)", type(error).__name__)
        return {"status": "unavailable"}
