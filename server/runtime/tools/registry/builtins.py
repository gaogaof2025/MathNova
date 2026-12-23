from functools import partial

from server.infrastructure.config.settings import settings
from server.runtime.tools.execution.runtime import (
    ToolCatalog, ToolDescriptor, ToolRetryPolicy, ToolRisk, ToolScope, ToolSource, global_tool_runtime,
)
from server.runtime.tools.vision.execution import IMAGE_TOOL_TIMEOUT_S, IMAGE_TOOL_CONCURRENCY
from server.runtime.tools.academic.search_tool import academic_search
from server.runtime.tools.files.read import read_local_file
from server.runtime.tools.vision.analyze_tool import image_analyze
from server.runtime.tools.math.school import SCHOOL_MATH_TOOLS
from server.runtime.tools.time.clock import get_current_time
from server.runtime.tools.web.fetch_tool import web_fetch


ALL_AVAILABLE_TOOLS = [read_local_file, get_current_time, web_fetch]


def register_builtin_tools(catalog: ToolCatalog | None = None) -> list[str]:
    if catalog is None:
        catalog = global_tool_runtime.catalog
    definitions = [
        ToolDescriptor(
            name=read_local_file.name,
            description=read_local_file.description,
            source=ToolSource.BUILTIN,
            provider="core",
            scopes=frozenset({ToolScope.COORDINATOR, ToolScope.WORKER}),
            capabilities=frozenset({"context.manage"}),
            read_only=True,
            concurrency_safe=True,
            timeout_s=10,
            retry=ToolRetryPolicy(max_attempts=1),
            factory=lambda: read_local_file.model_copy(deep=True),
        ),
        ToolDescriptor(
            name=get_current_time.name,
            description=get_current_time.description,
            source=ToolSource.BUILTIN,
            provider="core",
            scopes=frozenset({ToolScope.COORDINATOR, ToolScope.WORKER}),
            capabilities=frozenset({"system.time"}),
            read_only=True,
            concurrency_safe=True,
            timeout_s=5,
            retry=ToolRetryPolicy(max_attempts=2),
            factory=lambda: get_current_time.model_copy(deep=True),
        ),
        ToolDescriptor(
            name=web_fetch.name,
            description=web_fetch.description,
            source=ToolSource.BUILTIN,
            provider="web-access",
            scopes=frozenset({ToolScope.WORKER}),
            capabilities=frozenset({"web.fetch"}),
            risk=ToolRisk.MEDIUM,
            read_only=True,
            concurrency_safe=True,
            timeout_s=45,
            max_concurrency=4,
            retry=ToolRetryPolicy(max_attempts=2),
            factory=lambda: web_fetch.model_copy(deep=True),
        ),
        ToolDescriptor(
            name=academic_search.name,
            description=academic_search.description,
            source=ToolSource.BUILTIN,
            provider="academic-open-apis",
            scopes=frozenset({ToolScope.COORDINATOR, ToolScope.WORKER}),
            capabilities=frozenset({"academic.search"}),
            risk=ToolRisk.MEDIUM,
            read_only=True,
            concurrency_safe=True,
            timeout_s=35,
            max_concurrency=4,
            retry=ToolRetryPolicy(max_attempts=1),
            factory=lambda: academic_search.model_copy(deep=True),
        ),
        ToolDescriptor(
            name=image_analyze.name,
            description=image_analyze.description,
            source=ToolSource.BUILTIN,
            provider="vision-router",
            scopes=frozenset({ToolScope.WORKER}),
            capabilities=frozenset({"image.analyze"}),
            risk=ToolRisk.MEDIUM,
            read_only=True,
            concurrency_safe=True,
            timeout_s=IMAGE_TOOL_TIMEOUT_S,
            max_concurrency=IMAGE_TOOL_CONCURRENCY,
            retry=ToolRetryPolicy(max_attempts=1),
            persist_result=False,
            factory=lambda: image_analyze.model_copy(deep=True),
        ),
    ]
    for math_tool in SCHOOL_MATH_TOOLS:
        definitions.append(ToolDescriptor(
            name=math_tool.name,
            description=math_tool.description,
            source=ToolSource.BUILTIN,
            provider="school-math",
            scopes=frozenset({ToolScope.COORDINATOR}),
            capabilities=frozenset({"math.calculate"}),
            read_only=True,
            concurrency_safe=True,
            timeout_s=5,
            retry=ToolRetryPolicy(max_attempts=1),
            factory=partial(math_tool.model_copy, deep=True),
        ))
    from server.runtime.tools.learning.knowledge_graph import get_learning_prerequisites
    definitions.append(ToolDescriptor(
        name=get_learning_prerequisites.name,
        description=get_learning_prerequisites.description,
        source=ToolSource.BUILTIN, provider="math-knowledge-graph",
        scopes=frozenset({ToolScope.COORDINATOR}),
        capabilities=frozenset({"learning.prerequisites"}),
        read_only=True, concurrency_safe=True, timeout_s=5,
        retry=ToolRetryPolicy(max_attempts=1),
        factory=lambda: get_learning_prerequisites.model_copy(deep=True),
    ))
    if settings.NLP_AGENT_RAG_RETRIEVAL_ENABLED and settings.NLP_AGENT_RAG_DATABASE_URL.get_secret_value().strip():
        from server.runtime.tools.learning.document_search import search_learning_documents
        from server.runtime.tools.learning.mind_map import generate_mind_map
        definitions.append(ToolDescriptor(
            name=search_learning_documents.name,
            description=search_learning_documents.description,
            source=ToolSource.BUILTIN,
            provider="study-documents",
            scopes=frozenset({ToolScope.COORDINATOR}),
            capabilities=frozenset({"learning.documents.search"}),
            read_only=True,
            concurrency_safe=True,
            timeout_s=15,
            retry=ToolRetryPolicy(max_attempts=1),
            factory=lambda: search_learning_documents.model_copy(deep=True),
        ))
        definitions.append(ToolDescriptor(
            name=generate_mind_map.name,
            description=generate_mind_map.description,
            source=ToolSource.BUILTIN,
            provider="study-documents",
            scopes=frozenset({ToolScope.COORDINATOR}),
            capabilities=frozenset({"learning.documents.mind_map"}),
            idempotent=True,
            timeout_s=85,
            retry=ToolRetryPolicy(max_attempts=1),
            factory=lambda: generate_mind_map.model_copy(deep=True),
        ))
    registered: list[str] = []
    for descriptor in definitions:
        existing = catalog.get(descriptor.name)
        if existing is None:
            catalog.register(descriptor)
            registered.append(descriptor.name)
        elif existing.source != ToolSource.BUILTIN:
            raise ValueError(f"built-in tool collision: {descriptor.name}")
    return registered


def _register_compactable_tools() -> None:
    try:
        from server.runtime.context.compression.micro_compact import register_compactable_tool
        for tool in ALL_AVAILABLE_TOOLS:
            register_compactable_tool(tool.name)
    except Exception:
        pass


_register_compactable_tools()
register_builtin_tools()
