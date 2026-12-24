import logging

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from server.modules.knowledge_graph.service import prerequisite_context

logger = logging.getLogger(__name__)


class PrerequisiteInput(BaseModel):
    concept: str = Field(min_length=1, max_length=500, description="根据当前问题和会话明确的数学知识点名称")


@tool("get_learning_prerequisites", args_schema=PrerequisiteInput)
def get_learning_prerequisites(concept: str, config: RunnableConfig) -> dict:
    """查询数学知识点的先修关系。按当前题目选择并简讲必要先修，详略根据学生当场反馈调整。未匹配时继续教材教学。"""
    try:
        mastery = config.get("configurable", {}).get("concept_mastery") or {}
        return prerequisite_context(concept, mastery)
    except Exception as error:
        logger.warning("Prerequisite lookup unavailable (%s)", type(error).__name__)
        return {"status": "unavailable"}
