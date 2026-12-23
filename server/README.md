# 后端文件索引

从项目根目录进入 `server/`。表格中的路径都相对于本目录。每个包的 `__init__.py` 声明包边界，部分包还会导出公共对象。

## 按功能查找

| 需求 | 从这里开始 |
| --- | --- |
| 提交注册、登录和退出 | [认证路由](interfaces/http/routes/auth.py) → [认证服务](modules/auth/service.py) |
| 查看学生 ID 的格式和唯一性 | [格式约束](modules/users/schemas.py) → [数据库检查](modules/users/repository.py) → [唯一索引](infrastructure/database/mysql/models.py) |
| 设置用户角色和访问权限 | [权限目录](modules/permissions/catalog.py) · [授权服务](modules/permissions/service.py) |
| 个性化教学、学生画像与跨会话召回 | [后台调度](modules/personalization/service.py) · [对话注入](modules/personalization/injection.py) · [向量检索](modules/memory/retrieval.py) |
| 调整模型和提示词版本 | [配置](../configs/agent_config.yaml) · [模板目录](runtime/prompts/templates/) |
| 修改教学风格和引导规则 | [教学策略](runtime/prompts/templates/learning/policy.v1.2.md) · [模式](runtime/prompts/templates/learning/modes/) |
| 增加数学工具 | [数学计算](runtime/tools/math/school.py) · [工具注册](runtime/tools/registry/builtins.py) |
| 查询数学先修关系 | [知识图谱](modules/knowledge_graph/service.py) · [课程数据](modules/knowledge_graph/engine/curriculum/) |
| 定位教材检索和导图功能 | [教材检索](modules/retrieval/retrieval.py) · [思维导图](modules/mind_maps/service.py) |
| 查找会话和聊天历史 | [会话服务](modules/sessions/service.py) · [主对话记录](modules/sessions/transcripts.py) |
| 排查数据库连接 | [MySQL](infrastructure/database/mysql/engine.py) · [PostgreSQL](infrastructure/database/postgres/documents.py) |
| 使用旧启动命令 | [Web 兼容入口](web.py) · [Worker 兼容入口](worker.py) · [图谱入口](../zhishitupu.py) |

## 逐文件说明

### 网关 · application/gateway

| 文件 | 职责 |
| --- | --- |
| [analytics_time.py](application/gateway/analytics_time.py) | 按统计时区划分用量日期 |
| [contracts.py](application/gateway/contracts.py) | 定义请求、事件与状态协议 |
| [dispatch.py](application/gateway/dispatch.py) | 分派轮次并传递授权上下文 |
| [engine.py](application/gateway/engine.py) | 对接 LangGraph 的生成与流式事件 |
| [events.py](application/gateway/events.py) | 发布、缓存和回放事件 |
| [factory.py](application/gateway/factory.py) | 为宿主创建网关实例 |
| [mysql_repository.py](application/gateway/mysql_repository.py) | 读写 MySQL 轮次和网关状态 |
| [repository.py](application/gateway/repository.py) | 提供本地持久化实现与仓储接口 |
| [study_preparation.py](application/gateway/study_preparation.py) | 共享会话历史与教学轮次准备 |
| [service.py](application/gateway/service.py) | 协调会话、请求、取消和事件订阅 |
| [state.py](application/gateway/state.py) | 约定轮次状态读写接口 |
| [state_factory.py](application/gateway/state_factory.py) | 按配置加载状态工厂 |

### 对话轮次 · application/turns

| 文件 | 职责 |
| --- | --- |
| [execution.py](application/turns/execution.py) | 执行进程内对话任务 |
| [outbox_dispatcher.py](application/turns/outbox_dispatcher.py) | 转发事务发件箱记录 |
| [reliability.py](application/turns/reliability.py) | 协调任务认领、取消和可靠投递 |

### 教学和对话持久化 · application/turns/persistence

| 文件 | 职责 |
| --- | --- |
| [crud.py](application/turns/persistence/crud.py) | 封装课程和对话的数据库操作 |
| [schema.py](application/turns/persistence/schema.py) | 定义课程和事件写入命令 |
| [service.py](application/turns/persistence/service.py) | 管理课程修订冲突及事件排序 |

### 独立工作进程 · application/worker

| 文件 | 职责 |
| --- | --- |
| [__main__.py](application/worker/__main__.py) | 启动 Redis 消费进程 |
| [fencing.py](application/worker/fencing.py) | 校验任务认领代次，阻止过期执行者写入 |
| [runtime.py](application/worker/runtime.py) | 装配 Redis 消费、轮次执行和后台服务 |

### 配置 · infrastructure/config

| 文件 | 职责 |
| --- | --- |
| [paths.py](infrastructure/config/paths.py) | 定位项目根目录 |
| [runtime.py](infrastructure/config/runtime.py) | 合并 YAML 和开发者运行时覆盖配置 |
| [settings.py](infrastructure/config/settings.py) | 读取环境变量及服务配置 |

### 主数据库 · infrastructure/database/mysql

| 文件 | 职责 |
| --- | --- |
| [base.py](infrastructure/database/mysql/base.py) | 定义 ORM 基类和命名规则 |
| [config.py](infrastructure/database/mysql/config.py) | 校验连接池和超时参数 |
| [engine.py](infrastructure/database/mysql/engine.py) | 创建异步引擎和会话工厂 |
| [langgraph_checkpointer.py](infrastructure/database/mysql/langgraph_checkpointer.py) | 保存和恢复 LangGraph 检查点 |
| [models.py](infrastructure/database/mysql/models.py) | 声明用户、会话、权限等主表 |
| [runtime.py](infrastructure/database/mysql/runtime.py) | 管理数据库连接生命周期 |
| [second_wave.py](infrastructure/database/mysql/second_wave.py) | 持久化检查点、记忆和工具审计等状态 |
| [table_comments.py](infrastructure/database/mysql/table_comments.py) | 维护表和字段注释 |
| [tutoring_history.py](infrastructure/database/mysql/tutoring_history.py) | 映射历史辅导记录 |
| [uow.py](infrastructure/database/mysql/uow.py) | 管理工作单元及事务 |

### 教材数据库 · infrastructure/database/postgres

| 文件 | 职责 |
| --- | --- |
| [documents.py](infrastructure/database/postgres/documents.py) | 创建 PostgreSQL 引擎并加锁执行教材迁移 |

### 教材迁移 · infrastructure/database/postgres/migrations

| 文件 | 职责 |
| --- | --- |
| [env.py](infrastructure/database/postgres/migrations/env.py) | 装配 Alembic 运行环境 |

### 标识符 · infrastructure/identifiers

| 文件 | 职责 |
| --- | --- |
| [uuid.py](infrastructure/identifiers/uuid.py) | 校验 UUID 并生成智能体 ID |

### 日志 · infrastructure/logging

| 文件 | 职责 |
| --- | --- |
| [daily_handler.py](infrastructure/logging/daily_handler.py) | 按日期组织日志文件 |
| [logger.py](infrastructure/logging/logger.py) | 配置日志输出和遥测上下文 |

### 网络 · infrastructure/network

| 文件 | 职责 |
| --- | --- |
| [outbound.py](infrastructure/network/outbound.py) | 统一控制对外网络访问 |

### 可观测性 · infrastructure/observability

| 文件 | 职责 |
| --- | --- |
| [context.py](infrastructure/observability/context.py) | 维护请求及追踪上下文 |
| [tracing.py](infrastructure/observability/tracing.py) | 配置 LangSmith 并记录调用跨度 |

### Redis · infrastructure/redis

| 文件 | 职责 |
| --- | --- |
| [transport.py](infrastructure/redis/transport.py) | 传递轮次任务和实时事件，管理消费者 |

### 命令行 · interfaces/cli

| 文件 | 职责 |
| --- | --- |
| [banner.py](interfaces/cli/banner.py) | 显示启动信息与配置状态 |
| [commands.py](interfaces/cli/commands.py) | 运行交互聊天、检查配置和创建首个开发者 |

### Web 应用 · interfaces/http

| 文件 | 职责 |
| --- | --- |
| [__main__.py](interfaces/http/__main__.py) | 调用 Uvicorn 启动 Web 服务 |
| [app.py](interfaces/http/app.py) | 创建 FastAPI 应用、挂载路由和静态页面 |
| [authorization.py](interfaces/http/authorization.py) | 校验管理权限 |
| [contracts.py](interfaces/http/contracts.py) | 定义对外请求和响应模型 |
| [developer.py](interfaces/http/developer.py) | 汇总运行状态和工具概况 |
| [developer_runtime.py](interfaces/http/developer_runtime.py) | 读取和更新开发者配置 |
| [errors.py](interfaces/http/errors.py) | 将应用异常映射成 HTTP 响应 |
| [helpers.py](interfaces/http/helpers.py) | 构造错误详情和公开配置，提供授权会话工厂 |
| [lifespan.py](interfaces/http/lifespan.py) | 启动和关闭网关、订阅和后台任务 |

### 请求依赖 · interfaces/http/dependencies

| 文件 | 职责 |
| --- | --- |
| [auth.py](interfaces/http/dependencies/auth.py) | 为独立路由注入事务、用户及写权限 |
| [session.py](interfaces/http/dependencies/session.py) | 为应用绑定认证、身份和 CSRF 校验 |

### 中间件 · interfaces/http/middleware

| 文件 | 职责 |
| --- | --- |
| [requests.py](interfaces/http/middleware/requests.py) | 跟踪请求、记录授权审计和刷新会话 |

### HTTP 路由 · interfaces/http/routes

| 文件 | 职责 |
| --- | --- |
| [auth.py](interfaces/http/routes/auth.py) | 注册、登录、登出及 WebSocket 票据 |
| [chat.py](interfaces/http/routes/chat.py) | 提交、注入、取消对话与审批工具 |
| [developer.py](interfaces/http/routes/developer.py) | 管理模型、技能、工具与 MCP 配置 |
| [documents.py](interfaces/http/routes/documents.py) | 导入、预览及管理学习文档 |
| [feedback.py](interfaces/http/routes/feedback.py) | 提交、回复及管理用户反馈 |
| [health.py](interfaces/http/routes/health.py) | 存活和就绪检查 |
| [learning.py](interfaces/http/routes/learning.py) | 读取当前学习目录 |
| [permissions.py](interfaces/http/routes/permissions.py) | 管理角色、菜单、权限和审计 |
| [protocol.py](interfaces/http/routes/protocol.py) | 公布实时命令、事件和消息限制 |
| [quota.py](interfaces/http/routes/quota.py) | 管理计费、赠送、额度策略、归档和个人用量 |
| [realtime.py](interfaces/http/routes/realtime.py) | 注册实时连接入口 |
| [release_notes.py](interfaces/http/routes/release_notes.py) | 发布公告和读取已发布版本 |
| [sessions.py](interfaces/http/routes/sessions.py) | 管理会话、消息、摘要和轮次 |
| [settings.py](interfaces/http/routes/settings.py) | 公开工作区设置，隔离内部教学档案 |
| [storage.py](interfaces/http/routes/storage.py) | 查询和设置存储配额 |
| [uploads.py](interfaces/http/routes/uploads.py) | 处理图片等会话附件 |
| [users.py](interfaces/http/routes/users.py) | 管理个人资料、用户账号和密码 |
| [workspaces.py](interfaces/http/routes/workspaces.py) | 管理工作空间 |

### 实时通信 · interfaces/websocket

| 文件 | 职责 |
| --- | --- |
| [endpoint.py](interfaces/websocket/endpoint.py) | 管理 WebSocket 连接、订阅和消息分发 |
| [protocol.py](interfaces/websocket/protocol.py) | 编解码实时消息与控制事件 |

### 身份认证 · modules/auth

| 文件 | 职责 |
| --- | --- |
| [errors.py](modules/auth/errors.py) | 区分认证、来源和 CSRF 异常 |
| [passwords.py](modules/auth/passwords.py) | 配置 Argon2id 密码哈希器 |
| [rate_limit.py](modules/auth/rate_limit.py) | 记录登录失败次数和限流窗口 |
| [schemas.py](modules/auth/schemas.py) | 校验注册和登录请求 |
| [service.py](modules/auth/service.py) | 注册账号，验证数据库凭据并签发或撤销会话 |
| [sessions.py](modules/auth/sessions.py) | 管理同源会话和注入式认证 |

### 学习文档 · modules/documents

| 文件 | 职责 |
| --- | --- |
| [account_cleanup.py](modules/documents/account_cleanup.py) | 清理注销用户的教材资源 |
| [object_store.py](modules/documents/object_store.py) | 读写教材文件对象 |
| [repository.py](modules/documents/repository.py) | 保存文档信息、处理状态和清理任务 |
| [runtime.py](modules/documents/runtime.py) | 装配教材服务和后台任务 |
| [service.py](modules/documents/service.py) | 处理教材导入、查询和删除 |
| [upload_schemas.py](modules/documents/upload_schemas.py) | 定义会话上传响应 |

### 用户反馈 · modules/feedback

| 文件 | 职责 |
| --- | --- |
| [service.py](modules/feedback/service.py) | 管理反馈主题、消息和已读状态 |

### 数学知识图谱 · modules/knowledge_graph

| 文件 | 职责 |
| --- | --- |
| [assessment.py](modules/knowledge_graph/assessment.py) | 评估知识点掌握情况 |
| [service.py](modules/knowledge_graph/service.py) | 查询目标概念的直接先修和学习建议 |

### 图谱引擎 · modules/knowledge_graph/engine

| 文件 | 职责 |
| --- | --- |
| [__main__.py](modules/knowledge_graph/engine/__main__.py) | 命令行查询和导出覆盖清单 |
| [knowledge_graph.py](modules/knowledge_graph/engine/knowledge_graph.py) | 解析课标，建立概念关系并计算先修路径 |

### 图谱测试 · modules/knowledge_graph/engine/tests

| 文件 | 职责 |
| --- | --- |
| [test_math_graph.py](modules/knowledge_graph/engine/tests/test_math_graph.py) | 验证学段覆盖、概念和先修查询 |

### 教学 · modules/learning

| 文件 | 职责 |
| --- | --- |
| [context.py](modules/learning/context.py) | 定义讲解与引导上下文、教学材料和学习进度 |
| [emotional_support.py](modules/learning/emotional_support.py) | 判断情绪支持需求并组织回复 |
| [guided_reply.py](modules/learning/guided_reply.py) | 检查引导式回答并生成修正提示 |

## 个性化教学

| 文件 | 职责 |
| --- | --- |
| [modules/personalization/schemas.py](modules/personalization/schemas.py) | 参数约束和候选字段 |
| [modules/personalization/extractor.py](modules/personalization/extractor.py) | 规则预筛与辅助模型 JSON 调用 |
| [modules/personalization/evidence.py](modules/personalization/evidence.py) | 原话校验、临时要求过滤及隐式证据窗口 |
| [modules/personalization/changes.py](modules/personalization/changes.py) | 档案变更、证据与遗忘处理 |
| [modules/personalization/jobs.py](modules/personalization/jobs.py) | 后台转交已完成轮次、任务去重、租约与重试 |
| [modules/personalization/service.py](modules/personalization/service.py) | 协调提取、历史迁移、记忆反思及索引同步 |
| [modules/personalization/injection.py](modules/personalization/injection.py) | 按当前会话组装教学背景与召回记录 |
| [modules/student_profile/schemas.py](modules/student_profile/schemas.py) | 学段、年级、教材和学习背景约束 |
| [modules/student_profile/service.py](modules/student_profile/service.py) | 校验本人陈述及年级标准化 |
| [modules/student_profile/repository.py](modules/student_profile/repository.py) | 读取并保存学生档案 |
| [modules/preferences/schemas.py](modules/preferences/schemas.py) | 八项教学偏好及默认值 |
| [modules/preferences/service.py](modules/preferences/service.py) | 按教学模式和题目难度选择偏好 |
| [modules/preferences/repository.py](modules/preferences/repository.py) | 独立更新教学偏好及工作区字段 |
| [modules/memory/learning.py](modules/memory/learning.py) | 学习记忆读写、合并与召回计数 |
| [modules/memory/forgetting.py](modules/memory/forgetting.py) | 过期判断及容量淘汰 |
| [modules/memory/recall_gate.py](modules/memory/recall_gate.py) | 判断召回需求及解析追问指代 |
| [modules/memory/reflection.py](modules/memory/reflection.py) | 筛选归纳材料、验证洞察来源 |
| [modules/memory/retrieval.py](modules/memory/retrieval.py) | 同步向量、限定检索范围及多维评分 |
| [runtime/prompts/templates/personalization/extract.md](runtime/prompts/templates/personalization/extract.md) | 提取候选 |
| [runtime/prompts/templates/personalization/recall_gate.md](runtime/prompts/templates/personalization/recall_gate.md) | 判断历史信息需求 |
| [runtime/prompts/templates/personalization/merge.md](runtime/prompts/templates/personalization/merge.md) | 比较新旧记忆 |
| [runtime/prompts/templates/personalization/reflect.md](runtime/prompts/templates/personalization/reflect.md) | 生成有来源的洞察 |
| [runtime/prompts/templates/personalization/inject.md](runtime/prompts/templates/personalization/inject.md) | 将内部资料转为教学策略 |
| [0007_student_memory.py](infrastructure/database/postgres/migrations/versions/0007_student_memory.py) | 建立学习记忆向量表 |

### 长期记忆 · modules/memory

| 文件 | 职责 |
| --- | --- |
| [curator.py](modules/memory/curator.py) | 整理归档提取稳定记忆 |
| [extractor.py](modules/memory/extractor.py) | 兼容手动整理历史归档的调用 |
| [injection.py](modules/memory/injection.py) | 选择需要注入当前会话的内容 |
| [manager.py](modules/memory/manager.py) | 管理本地记忆文件 |
| [mysql_manager.py](modules/memory/mysql_manager.py) | 读写 MySQL 记忆 |
| [prompt.py](modules/memory/prompt.py) | 构建记忆相关提示词 |
| [runtime.py](modules/memory/runtime.py) | 装配记忆运行环境 |
| [service.py](modules/memory/service.py) | 协调记忆存取与归档 |
| [types.py](modules/memory/types.py) | 定义记忆配置和数据结构 |

### 思维导图 · modules/mind_maps

| 文件 | 职责 |
| --- | --- |
| [messages.py](modules/mind_maps/messages.py) | 组织导图消息与链接 |
| [render.py](modules/mind_maps/render.py) | 渲染导图内容 |
| [service.py](modules/mind_maps/service.py) | 检索教材并生成导图 |
| [storage.py](modules/mind_maps/storage.py) | 保存导图和解析访问路径 |

### 角色权限 · modules/permissions

| 文件 | 职责 |
| --- | --- |
| [audit.py](modules/permissions/audit.py) | 记录授权判断和审计上下文 |
| [authorization.py](modules/permissions/authorization.py) | 定义权限和资源，执行访问判断 |
| [catalog.py](modules/permissions/catalog.py) | 维护角色、权限及菜单目录 |
| [identity.py](modules/permissions/identity.py) | 表示已认证用户及访问拒绝异常 |
| [service.py](modules/permissions/service.py) | 查询身份，管理角色、授权范围及成员关系 |

### 额度计费 · modules/quota

| 文件 | 职责 |
| --- | --- |
| [bootstrap.py](modules/quota/bootstrap.py) | 初始化和校验计价规则 |
| [builtin_pricing.py](modules/quota/builtin_pricing.py) | 维护内置价格表 |
| [contracts.py](modules/quota/contracts.py) | 定义用量与配额协议 |
| [errors.py](modules/quota/errors.py) | 表示额度拒绝和计费异常 |
| [management.py](modules/quota/management.py) | 管理策略、绑定和授予 |
| [models.py](modules/quota/models.py) | 映射计费和配额数据表 |
| [notifications.py](modules/quota/notifications.py) | 推送用量变更通知 |
| [operations.py](modules/quota/operations.py) | 执行赠送、修复、对账和归档 |
| [policy.py](modules/quota/policy.py) | 解析适用的额度策略 |
| [pricing.py](modules/quota/pricing.py) | 计算模型和工具成本 |
| [reaper.py](modules/quota/reaper.py) | 回收过期预留额度 |
| [reporting.py](modules/quota/reporting.py) | 上报计费用量 |
| [reservation.py](modules/quota/reservation.py) | 处理额度预留和结算 |
| [rollout.py](modules/quota/rollout.py) | 选择启用额度限制的用户和空间 |
| [service.py](modules/quota/service.py) | 协调额度查询及执行 |
| [usage.py](modules/quota/usage.py) | 记录和查询使用量 |

### 更新公告 · modules/release_notes

| 文件 | 职责 |
| --- | --- |
| [service.py](modules/release_notes/service.py) | 管理版本公告及发布状态 |

### 教材检索 · modules/retrieval

| 文件 | 职责 |
| --- | --- |
| [chunking.py](modules/retrieval/chunking.py) | 将教材按结构切块 |
| [citations.py](modules/retrieval/citations.py) | 构建引文及出处 |
| [embedding_repository.py](modules/retrieval/embedding_repository.py) | 保存分块向量 |
| [embeddings.py](modules/retrieval/embeddings.py) | 生成文本向量 |
| [figures.py](modules/retrieval/figures.py) | 提取教材插图并补充描述 |
| [mineru_client.py](modules/retrieval/mineru_client.py) | 提交和读取 MinerU 解析任务 |
| [pdf_ingestion.py](modules/retrieval/pdf_ingestion.py) | 协调 PDF 导入 |
| [pdf_parts.py](modules/retrieval/pdf_parts.py) | 拆分和合并 PDF 解析结果 |
| [pipeline.py](modules/retrieval/pipeline.py) | 编排解析、分块和索引流程 |
| [repository.py](modules/retrieval/repository.py) | 记录索引任务和分块 |
| [rerank.py](modules/retrieval/rerank.py) | 对候选片段重排序 |
| [retrieval.py](modules/retrieval/retrieval.py) | 组合检索结果与证据 |
| [search_repository.py](modules/retrieval/search_repository.py) | 执行全文和向量查询 |
| [terms.py](modules/retrieval/terms.py) | 中文分词、关键词标准化以及 BM25 词频和长度统计 |

### 会话 · modules/sessions

| 文件 | 职责 |
| --- | --- |
| [context.py](modules/sessions/context.py) | 维护会话身份及本地上下文状态 |
| [incremental_summary.py](modules/sessions/incremental_summary.py) | 合并新增对话摘要 |
| [service.py](modules/sessions/service.py) | 创建、查找、重命名和删除会话 |
| [summary.py](modules/sessions/summary.py) | 生成摘要及调度后台更新 |
| [title_text.py](modules/sessions/title_text.py) | 清洗会话标题 |
| [transcripts.py](modules/sessions/transcripts.py) | 保存和读取主会话记录 |

### 存储空间 · modules/storage

| 文件 | 职责 |
| --- | --- |
| [policy.py](modules/storage/policy.py) | 定义存储分区和限额规则 |
| [quota.py](modules/storage/quota.py) | 预留、核销和释放存储额度 |
| [schemas.py](modules/storage/schemas.py) | 校验空间管理请求 |
| [service.py](modules/storage/service.py) | 统计和核对账户存储用量 |

### 用户管理 · modules/users

| 文件 | 职责 |
| --- | --- |
| [cleanup.py](modules/users/cleanup.py) | 清理本地用户数据 |
| [errors.py](modules/users/errors.py) | 声明用户管理异常 |
| [purge.py](modules/users/purge.py) | 在事务中清理账户关联记录 |
| [repository.py](modules/users/repository.py) | 检查 ID 占用并统一个人空间标识 |
| [schemas.py](modules/users/schemas.py) | 校验用户资料和管理请求 |
| [service.py](modules/users/service.py) | 创建用户、分配默认角色、修改密码和管理账号状态 |

### 工作空间 · modules/workspaces

| 文件 | 职责 |
| --- | --- |
| [schemas.py](modules/workspaces/schemas.py) | 定义工作空间数据结构 |
| [service.py](modules/workspaces/service.py) | 处理工作空间与成员管理 |

### 智能体 · runtime/agents

| 文件 | 职责 |
| --- | --- |
| [execution.py](runtime/agents/execution.py) | 管理轮次预算、执行限制和终止条件 |
| [graph.py](runtime/agents/graph.py) | 组装 LangGraph 工作流和工具节点 |
| [llm_factory.py](runtime/agents/llm_factory.py) | 创建主智能体、子智能体和辅助模型 |
| [state.py](runtime/agents/state.py) | 定义图状态 |

### 主智能体 · runtime/agents/coordinator

| 文件 | 职责 |
| --- | --- |
| [node.py](runtime/agents/coordinator/node.py) | 执行推理、选择工具并组织回复 |
| [runtime.py](runtime/agents/coordinator/runtime.py) | 维护协调过程的运行上下文 |

### 子智能体 · runtime/agents/workers

| 文件 | 职责 |
| --- | --- |
| [events.py](runtime/agents/workers/events.py) | 发布任务事件 |
| [lifecycle.py](runtime/agents/workers/lifecycle.py) | 管理状态转换、重试和资源预算 |
| [messaging.py](runtime/agents/workers/messaging.py) | 定义追加消息的输入和输出 |
| [protocol.py](runtime/agents/workers/protocol.py) | 定义工作命令及等待策略 |
| [results.py](runtime/agents/workers/results.py) | 定义结果、用量和错误结构 |
| [task_manager.py](runtime/agents/workers/task_manager.py) | 管理并行任务、通知和等待 |
| [transcripts.py](runtime/agents/workers/transcripts.py) | 记录子智能体元数据及独立对话 |

### 上下文 · runtime/context

| 文件 | 职责 |
| --- | --- |
| [conversation.py](runtime/context/conversation.py) | 组织历史对话 |
| [tokens.py](runtime/context/tokens.py) | 估算消息与工具定义的令牌成本 |

### 上下文压缩 · runtime/context/compression

| 文件 | 职责 |
| --- | --- |
| [auto_compact.py](runtime/context/compression/auto_compact.py) | 按预算自动生成摘要 |
| [context_collapse.py](runtime/context/compression/context_collapse.py) | 折叠可归档的历史上下文 |
| [context_manager.py](runtime/context/compression/context_manager.py) | 选择并组合压缩策略 |
| [internal_context.py](runtime/context/compression/internal_context.py) | 区分内部信息和对外消息 |
| [message_integrity.py](runtime/context/compression/message_integrity.py) | 修复工具请求与结果的配对 |
| [micro_compact.py](runtime/context/compression/micro_compact.py) | 压缩可重建工具输出 |
| [session_compression.py](runtime/context/compression/session_compression.py) | 压缩会话记录 |
| [snip_compact.py](runtime/context/compression/snip_compact.py) | 按消息区间精简历史 |
| [tool_persistence.py](runtime/context/compression/tool_persistence.py) | 将过长工具结果持久化 |

### 外部工具协议 · runtime/mcp

| 文件 | 职责 |
| --- | --- |
| [client.py](runtime/mcp/client.py) | 管理 MCP 客户端连接和工具调用 |

### 模型运行时 · runtime/models

| 文件 | 职责 |
| --- | --- |
| [contracts.py](runtime/models/contracts.py) | 定义供应商、预设和路由参数 |
| [task_temperature.py](runtime/models/task_temperature.py) | 辅助任务独立温度配置和校验 |
| [factory.py](runtime/models/factory.py) | 创建模型和适配器 |
| [network.py](runtime/models/network.py) | 处理模型请求的网络参数 |
| [normalization.py](runtime/models/normalization.py) | 统一模型返回结构 |
| [registry.py](runtime/models/registry.py) | 注册和查找模型供应商适配器 |
| [reporters.py](runtime/models/reporters.py) | 报告用量和调用事件 |
| [runtime.py](runtime/models/runtime.py) | 按预设执行请求、流式响应和重试 |
| [selection.py](runtime/models/selection.py) | 根据任务选择模型配置 |
| [usage.py](runtime/models/usage.py) | 统计令牌用量及归属 |

### 模型适配器 · runtime/models/adapters

| 文件 | 职责 |
| --- | --- |
| [deepseek.py](runtime/models/adapters/deepseek.py) | 适配 DeepSeek |
| [glm.py](runtime/models/adapters/glm.py) | 适配 GLM |
| [kimi.py](runtime/models/adapters/kimi.py) | 适配 Kimi |
| [openai_compatible.py](runtime/models/adapters/openai_compatible.py) | 封装 OpenAI 兼容协议 |
| [qwen.py](runtime/models/adapters/qwen.py) | 适配通义千问 |

### 提示词 · runtime/prompts

| 文件 | 职责 |
| --- | --- |
| [cache.py](runtime/prompts/cache.py) | 缓存已加载模板 |
| [manager.py](runtime/prompts/manager.py) | 按场景组装提示词 |
| [registry.py](runtime/prompts/registry.py) | 注册模板和版本并定位文件 |
| [renderer.py](runtime/prompts/renderer.py) | 填充模板变量 |
| [validator.py](runtime/prompts/validator.py) | 检查模板声明和必需变量 |

### 技能 · runtime/skills

| 文件 | 职责 |
| --- | --- |
| [loader.py](runtime/skills/loader.py) | 加载技能定义和子智能体配置 |

### 任务控制 · runtime/tools/control

| 文件 | 职责 |
| --- | --- |
| [snip.py](runtime/tools/control/snip.py) | 精简指定对话区间 |
| [snip_schemas.py](runtime/tools/control/snip_schemas.py) | 定义精简请求和结果 |
| [task_stop.py](runtime/tools/control/task_stop.py) | 停止运行中任务 |
| [task_stop_schemas.py](runtime/tools/control/task_stop_schemas.py) | 定义停止命令和结果 |
| [worker.py](runtime/tools/control/worker.py) | 创建子智能体并向已有任务发送消息 |

### 工具执行 · runtime/tools/execution

| 文件 | 职责 |
| --- | --- |
| [node.py](runtime/tools/execution/node.py) | 连接 LangGraph 与工具运行时 |
| [runtime.py](runtime/tools/execution/runtime.py) | 管理工具授权、执行、限流和结果 |
| [safety.py](runtime/tools/execution/safety.py) | 检查文件路径及工具操作范围 |

### 文件 · runtime/tools/files

| 文件 | 职责 |
| --- | --- |
| [read.py](runtime/tools/files/read.py) | 按权限和长度限制读取本地文件 |

### 教学工具 · runtime/tools/learning

| 文件 | 职责 |
| --- | --- |
| [document_search.py](runtime/tools/learning/document_search.py) | 搜索学生教材 |
| [knowledge_graph.py](runtime/tools/learning/knowledge_graph.py) | 查询知识图谱先修关系 |
| [mind_map.py](runtime/tools/learning/mind_map.py) | 调用思维导图服务 |

### 数学工具 · runtime/tools/math

| 文件 | 职责 |
| --- | --- |
| [school.py](runtime/tools/math/school.py) | 提供中学代数、几何、函数和统计计算 |

### 自然语言处理 · runtime/tools/nlp

| 文件 | 职责 |
| --- | --- |
| [bleu.py](runtime/tools/nlp/bleu.py) | 计算 BLEU |
| [classification_metrics.py](runtime/tools/nlp/classification_metrics.py) | 计算分类指标 |
| [ngrams.py](runtime/tools/nlp/ngrams.py) | 构造和比对 N 元组 |
| [retrieval_metrics.py](runtime/tools/nlp/retrieval_metrics.py) | 评估检索准确率 |
| [tfidf.py](runtime/tools/nlp/tfidf.py) | 计算 TF-IDF |
| [tokenization.py](runtime/tools/nlp/tokenization.py) | 将文本切分为词元 |
| [tools.py](runtime/tools/nlp/tools.py) | 声明 NLP 工具及清单 |

### 工具注册 · runtime/tools/registry

| 文件 | 职责 |
| --- | --- |
| [builtins.py](runtime/tools/registry/builtins.py) | 注册内置工具 |
| [catalog.py](runtime/tools/registry/catalog.py) | 按角色组装可用工具集合 |
| [config.py](runtime/tools/registry/config.py) | 解析工具策略和子智能体配置 |
| [custom.py](runtime/tools/registry/custom.py) | 加载自定义模块及插件 |

### 时间 · runtime/tools/time

| 文件 | 职责 |
| --- | --- |
| [clock.py](runtime/tools/time/clock.py) | 读取当前时间 |

### 图像处理 · runtime/tools/vision

| 文件 | 职责 |
| --- | --- |
| [analyze_tool.py](runtime/tools/vision/analyze_tool.py) | 暴露图像分析工具 |
| [batch.py](runtime/tools/vision/batch.py) | 并行执行图片请求并保留部分结果 |
| [config.py](runtime/tools/vision/config.py) | 读取图像处理配置 |
| [contracts.py](runtime/tools/vision/contracts.py) | 定义图片请求、证据和错误结构 |
| [execution.py](runtime/tools/vision/execution.py) | 估算多图轮次时限 |
| [imaging.py](runtime/tools/vision/imaging.py) | 预处理图像 |
| [input_resolver.py](runtime/tools/vision/input_resolver.py) | 解析会话中的上传路径 |
| [ocr.py](runtime/tools/vision/ocr.py) | 加载 OCR 模型并识别文字 |
| [providers.py](runtime/tools/vision/providers.py) | 封装图像服务供应商 |
| [router.py](runtime/tools/vision/router.py) | 选择图像分析路径 |
| [safety.py](runtime/tools/vision/safety.py) | 校验文件类型、尺寸和像素限制 |
| [service.py](runtime/tools/vision/service.py) | 协调文字识别与视觉问答 |
| [signals.py](runtime/tools/vision/signals.py) | 提取图像分析信号 |
| [vlm.py](runtime/tools/vision/vlm.py) | 调用视觉语言模型 |

### 网页读取 · runtime/tools/web

| 文件 | 职责 |
| --- | --- |
| [cache.py](runtime/tools/web/cache.py) | 缓存网页结果 |
| [config.py](runtime/tools/web/config.py) | 读取网页工具参数 |
| [contracts.py](runtime/tools/web/contracts.py) | 定义请求和响应结构 |
| [extractors.py](runtime/tools/web/extractors.py) | 提取网页正文 |
| [fetch.py](runtime/tools/web/fetch.py) | 获取网页并处理重定向 |
| [fetch_tool.py](runtime/tools/web/fetch_tool.py) | 暴露网页读取工具 |
| [network_safety.py](runtime/tools/web/network_safety.py) | 检查目标地址及访问范围 |

## 模板、课程数据和历史记录

- [提示词模板](runtime/prompts/templates/)中，coordinator 和 worker 文件按版本定义角色。learning 目录按讲解、引导两种模式及难度和主题组织。emotion、memory、session、compression 分别处理情绪支持、长期记忆、会话摘要和上下文压缩，retry、runtime、tool 定义异常恢复及工具约束。
- [图谱引擎](modules/knowledge_graph/engine/)中的 course_sections.json 记录课标章节，curriculum 保存分学段课程数据，coverage.md 和 high_school_checklist.md 用于核对覆盖范围。
- [MySQL 迁移](../migrations/versions/)按修订号维护主库历史。[教材迁移](infrastructure/database/postgres/migrations/versions/)按顺序建立文档、分块、向量、全文检索及导图表。
- [脚本测试](../scripts/)覆盖压缩、会话和注册等行为。图谱测试与引擎同目录。根目录的本地 tests 覆盖 API、权限、运行时、存储及前端集成测试支持。


### 提示词安全 · runtime/security

| 文件 | 职责 |
| --- | --- |
| [policy.py](runtime/security/policy.py) | 安全配置与限制 |
| [rules.py](runtime/security/rules.py) | 文本标准化与确定性风险规则 |
| [detector.py](runtime/security/detector.py) | 独立语义风险分类 |
| [input_guard.py](runtime/security/input_guard.py) | 用户输入初筛、条件式分类及拦截 |
| [output_guard.py](runtime/security/output_guard.py) | 完整回复、秘密及提示词片段检查 |
| [document_guard.py](runtime/security/document_guard.py) | 教材片段检测与候选筛选 |
| [audit.py](runtime/security/audit.py) | 安全事件摘要记录 |
