"""LangChain wrapper exposing image analysis through the unified runtime."""

from __future__ import annotations

# RunnableConfig 携带 LangChain 运行时配置，tool 用于将普通函数封装成 Agent 可调用的工具。
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from server.modules.sessions.context import SessionContext
from server.runtime.tools.vision.contracts import (
    ImageAnalyzeInput,
    ImageLanguage,
    ImageOutputFormat,
    ImageTask,
    VisionError,
    VisionErrorCode,
)
from server.runtime.tools.vision.service import build_image_analyze_service
from server.runtime.tools.vision.config import get_vision_config


# 注册工具名称和参数模型，LangChain 根据 ImageAnalyzeInput 生成工具参数结构并校验输入。
# 函数是异步的，执行图片分析时可以等待 OCR 或网络请求。
@tool("image_analyze", args_schema=ImageAnalyzeInput)
async def image_analyze(
    image: str,  # 图片引用，由服务层在当前会话的受控上传目录中解析。
    config: RunnableConfig,  # 运行时注入的会话与执行配置，例如 thread_id。
    task: ImageTask = "auto",  # 自动判断识别路线，也可以指定 OCR、问答、表格等任务。
    question: str | None = None,  # 学生针对图片提出的问题，可为空。
    output_format: ImageOutputFormat = "markdown",  # 控制识别结果的展示格式。
    language: ImageLanguage = "auto",  # 图片文字语言，默认自动处理。
    max_chars: int = 20_000,  # 文本输出的字符数上限，服务层还会结合自身配置限制。
) -> str:
    """识别或理解受控上传目录中的图片，返回不可信标记的结构化 JSON。"""

    # 延迟导入额度和模型用量模块，工具实际执行时才加载这些依赖。
    # 这样，系统注册、发现工具时无需提前初始化计量运行时。
    from server.runtime.models.usage import BillableFeatureUsage
    from server.modules.quota.reporting import (
        begin_billable_tool_usage,
        cancel_billable_tool_usage,
        complete_billable_tool_usage,
    )

    # 将独立参数封装成统一的 Pydantic 请求对象，传递给图片分析服务。
    request = ImageAnalyzeInput(
        image=image,
        task=task,
        question=question,
        output_format=output_format,
        language=language,
        max_chars=max_chars,
    )
    # 记录本次纯 OCR 操作的额度预占对象，供后续完成结算或失败释放使用。
    billing_invocation = None

    # 服务层在读取图片并完成路由判断后、正式调用识别组件前执行这个回调。
    async def reserve_ocr_usage(asset, route: str, task_executed: str) -> None:
        # nonlocal 允许内部函数修改外层 image_analyze 函数中的变量。
        nonlocal billing_invocation
        # 仅纯 OCR 路线在此处预占图片额度；视觉模型调用使用模型运行时的用量统计。
        if route != "ocr":
            return
        reference = asset.reference
        # 使用图片的宽、高和实际识别任务计算图片计量单位（1、2 或 3）。
        # 这里计算的是项目内部的图片用量单位，并非 OCR 的置信度或 Token 数。
        image_units = get_vision_config().vlm.fallback_image_units(
            width=reference.width,
            height=reference.height,
            task=task_executed,
        )
        # 在识别开始前登记并预占相应额度，保存返回的调用记录。
        billing_invocation = await begin_billable_tool_usage(
            tool_name="image_analyze",
            feature_usage=BillableFeatureUsage(image_units=image_units),
        )

    try:
        try:
            # 从运行时配置提取当前会话、账号、工作区等上下文。
            # require=True 要求存在 thread_id，以便按会话隔离上传的图片。
            context = SessionContext.from_config(config, require=True)
        except ValueError:
            # 将上下文校验错误转换成图片识别领域的统一错误类型。
            # from None 隐藏原始异常链，使错误表达更加清楚。
            raise VisionError(
                VisionErrorCode.SESSION_CONTEXT_REQUIRED,
                "图片分析需要有效的会话上下文",
            ) from None
        # 根据项目配置和会话上下文组装图片解析器、路由器、OCR 与视觉模型。
        service = build_image_analyze_service(context=context)
        # 交给 service.analyze 执行图片校验、路由、识别、降级和结果封装。
        # before_provider 是识别前调用的回调函数，用于上述纯 OCR 额度预占。
        response = await service.analyze(
            request,
            before_provider=reserve_ocr_usage,
        )
    except VisionError as error:
        # 对已定义的图片识别异常，释放此前预占的额度，并返回结构化错误 JSON。
        await cancel_billable_tool_usage(billing_invocation)
        return error.to_response().model_dump_json()
    except BaseException:
        # 覆盖其他异常以及异步任务取消等情况，释放预占额度后继续向上抛出异常。
        await cancel_billable_tool_usage(billing_invocation)
        raise
    # 服务正常返回时完成用量结算。如果没有纯 OCR 预占记录，此调用直接返回。
    await complete_billable_tool_usage(billing_invocation)
    # 将 Pydantic 响应对象转换成 JSON 字符串，省略值为 None 的字段。
    # LangChain 工具将该结果交回调用它的 Agent 或 Worker。
    return response.model_dump_json(exclude_none=True)
