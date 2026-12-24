# MathNova 后端目录树

按当前实际文件生成，包含 server 下的源码、提示词、课程数据及 PostgreSQL 迁移。根目录的历史 MySQL 迁移、测试、部署及运维脚本另行按组定位。

```text
MathNova/
├── main.py  # 项目统一启动、命令分派与服务入口
├── configs/
│   └── agent_config.yaml  # 配置模型、智能体、工具与运行参数
└── server/  # Python 后端
    ├── application/  # 应用编排与请求执行
    │   ├── gateway/  # 统一请求调度
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── analytics_time.py  # 按统计时区划分用量日期
    │   │   ├── contracts.py  # 定义请求、事件与状态协议
    │   │   ├── dispatch.py  # 分派轮次并传递授权上下文
    │   │   ├── engine.py  # 对接 LangGraph 的生成与流式事件
    │   │   ├── events.py  # 发布、缓存和回放事件
    │   │   ├── factory.py  # 为宿主创建网关实例
    │   │   ├── mysql_repository.py  # 读写 MySQL 轮次和网关状态
    │   │   ├── repository.py  # 提供本地持久化实现与仓储接口
    │   │   ├── service.py  # 协调会话、请求、取消和事件订阅
    │   │   ├── state_factory.py  # 按配置加载状态工厂
    │   │   ├── state.py  # 约定轮次状态读写接口
    │   │   └── study_preparation.py  # 共享会话历史与教学轮次准备
    │   ├── turns/  # 对话轮次执行与持久化
    │   │   ├── persistence/  # 轮次数据持久化
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── crud.py  # 封装课程和对话的数据库操作
    │   │   │   ├── schema.py  # 定义课程和事件写入命令
    │   │   │   └── service.py  # 管理课程修订冲突及事件排序
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── execution.py  # 执行进程内对话任务
    │   │   ├── outbox_dispatcher.py  # 转发事务发件箱记录
    │   │   └── reliability.py  # 协调任务认领、取消和可靠投递
    │   ├── worker/  # 独立后台进程
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── __main__.py  # 启动 Redis 消费进程
    │   │   ├── fencing.py  # 校验任务认领代次，阻止过期执行者写入
    │   │   └── runtime.py  # 装配 Redis 消费、轮次执行和后台服务
    │   └── __init__.py  # 声明 Python 包并按需导出公开接口
    ├── infrastructure/  # 配置、数据库、Redis 等公共设施
    │   ├── config/  # 配置加载
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── paths.py  # 定位项目根目录
    │   │   ├── runtime.py  # 合并 YAML 和开发者运行时覆盖配置
    │   │   ├── settings.py  # 读取环境变量及服务配置
    │   │   └── task_temperatures.py  # 加载各任务独立温度配置
    │   ├── database/  # 数据库访问基础设施
    │   │   ├── mysql/  # MySQL 主业务数据库
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── base.py  # 定义 ORM 基类和命名规则
    │   │   │   ├── config.py  # 校验连接池和超时参数
    │   │   │   ├── engine.py  # 创建异步引擎和会话工厂
    │   │   │   ├── langgraph_checkpointer.py  # 保存和恢复 LangGraph 检查点
    │   │   │   ├── models.py  # 声明用户、会话、权限等主表
    │   │   │   ├── runtime.py  # 管理数据库连接生命周期
    │   │   │   ├── second_wave.py  # 持久化检查点、记忆和工具审计等状态
    │   │   │   ├── table_comments.py  # 维护表和字段注释
    │   │   │   ├── tutoring_history.py  # 映射历史辅导记录
    │   │   │   └── uow.py  # 管理工作单元及事务
    │   │   ├── postgres/  # PostgreSQL 与向量索引
    │   │   │   ├── migrations/  # 数据库迁移
    │   │   │   │   ├── versions/  # 迁移版本
    │   │   │   │   │   ├── 0001_document_storage.py  # 建立教材文档存储表
    │   │   │   │   │   ├── 0002_document_chunks.py  # 建立文档分块表
    │   │   │   │   │   ├── 0003_pdf_parts.py  # 建立超长 PDF 分片状态表
    │   │   │   │   │   ├── 0004_chunk_embeddings.py  # 建立分块向量表
    │   │   │   │   │   ├── 0005_chunk_text_search.py  # 建立分块全文索引
    │   │   │   │   │   ├── 0006_mind_maps.py  # 建立思维导图存储表
    │   │   │   │   │   ├── 0007_student_memory.py  # 建立学习记忆向量表
    │   │   │   │   │   ├── 0008_rag_security.py  # 添加教材片段安全状态
    │   │   │   │   │   └── 0009_bm25.py  # 增加 BM25 词频与长度索引
    │   │   │   │   └── env.py  # 装配 Alembic 运行环境
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   └── documents.py  # 创建 PostgreSQL 引擎并加锁执行教材迁移
    │   │   └── __init__.py  # 声明 Python 包并按需导出公开接口
    │   ├── identifiers/  # 唯一标识生成
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   └── uuid.py  # 校验 UUID 并生成智能体 ID
    │   ├── logging/  # 日志
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── daily_handler.py  # 按日期组织日志文件
    │   │   └── logger.py  # 配置日志输出和遥测上下文
    │   ├── network/  # 网络访问
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   └── outbound.py  # 统一控制对外网络访问
    │   ├── observability/  # 执行轨迹与监控
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── context.py  # 维护请求及追踪上下文
    │   │   └── tracing.py  # 配置 LangSmith 并记录调用跨度
    │   ├── redis/  # Redis 消息传输
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   └── transport.py  # 传递轮次任务和实时事件，管理消费者
    │   └── __init__.py  # 声明 Python 包并按需导出公开接口
    ├── interfaces/  # CLI、HTTP 和 WebSocket 入口
    │   ├── cli/  # 命令行
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── banner.py  # 显示启动信息与配置状态
    │   │   └── commands.py  # 运行交互聊天、检查配置和创建首个开发者
    │   ├── http/  # HTTP 服务
    │   │   ├── dependencies/  # 接口依赖
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── auth.py  # 为独立路由注入事务、用户及写权限
    │   │   │   └── session.py  # 为应用绑定认证、身份和 CSRF 校验
    │   │   ├── middleware/  # 请求中间件
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   └── requests.py  # 跟踪请求、记录授权审计和刷新会话
    │   │   ├── routes/  # 业务 API 路由
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── auth.py  # 注册、登录、登出及 WebSocket 票据
    │   │   │   ├── chat.py  # 提交、注入、取消对话与审批工具
    │   │   │   ├── developer.py  # 管理模型、技能、工具与 MCP 配置
    │   │   │   ├── documents.py  # 导入、预览及管理学习文档
    │   │   │   ├── feedback.py  # 提交、回复及管理用户反馈
    │   │   │   ├── health.py  # 存活和就绪检查
    │   │   │   ├── learning.py  # 读取当前学习目录
    │   │   │   ├── permissions.py  # 管理角色、菜单、权限和审计
    │   │   │   ├── protocol.py  # 公布实时命令、事件和消息限制
    │   │   │   ├── quota.py  # 管理计费、赠送、额度策略、归档和个人用量
    │   │   │   ├── realtime.py  # 注册实时连接入口
    │   │   │   ├── release_notes.py  # 发布公告和读取已发布版本
    │   │   │   ├── sessions.py  # 管理会话、消息、摘要和轮次
    │   │   │   ├── settings.py  # 公开工作区设置，隔离内部教学档案
    │   │   │   ├── storage.py  # 查询和设置存储配额
    │   │   │   ├── uploads.py  # 处理图片等会话附件
    │   │   │   ├── users.py  # 管理个人资料、用户账号和密码
    │   │   │   └── workspaces.py  # 管理工作空间
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── __main__.py  # 调用 Uvicorn 启动 Web 服务
    │   │   ├── app.py  # 创建 FastAPI 应用、挂载路由和静态页面
    │   │   ├── authorization.py  # 校验管理权限
    │   │   ├── contracts.py  # 定义对外请求和响应模型
    │   │   ├── developer_runtime.py  # 读取和更新开发者配置
    │   │   ├── developer.py  # 汇总运行状态和工具概况
    │   │   ├── errors.py  # 将应用异常映射成 HTTP 响应
    │   │   ├── helpers.py  # 构造错误详情和公开配置，提供授权会话工厂
    │   │   └── lifespan.py  # 启动和关闭网关、订阅和后台任务
    │   ├── websocket/  # 实时双向通信
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── endpoint.py  # 管理 WebSocket 连接、订阅和消息分发
    │   │   └── protocol.py  # 编解码实时消息与控制事件
    │   └── __init__.py  # 声明 Python 包并按需导出公开接口
    ├── modules/  # 独立业务模块
    │   ├── auth/  # 注册登录与认证
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── errors.py  # 区分认证、来源和 CSRF 异常
    │   │   ├── passwords.py  # 配置 Argon2id 密码哈希器
    │   │   ├── rate_limit.py  # 记录登录失败次数和限流窗口
    │   │   ├── schemas.py  # 校验注册和登录请求
    │   │   ├── service.py  # 注册账号，验证数据库凭据并签发或撤销会话
    │   │   └── sessions.py  # 管理同源会话和注入式认证
    │   ├── documents/  # 教材上传与管理
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── account_cleanup.py  # 清理注销用户的教材资源
    │   │   ├── object_store.py  # 读写教材文件对象
    │   │   ├── repository.py  # 保存文档信息、处理状态和清理任务
    │   │   ├── runtime.py  # 装配教材服务和后台任务
    │   │   ├── service.py  # 处理教材导入、查询和删除
    │   │   └── upload_schemas.py  # 定义会话上传响应
    │   ├── feedback/  # 用户反馈
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   └── service.py  # 管理反馈主题、消息和已读状态
    │   ├── knowledge_graph/  # 数学知识图谱
    │   │   ├── engine/  # 图谱构建与查询引擎
    │   │   │   ├── curriculum/  # 各学段知识节点与先修关系
    │   │   │   │   ├── high_school_all.txt  # 保存统一高中知识点和先修依赖
    │   │   │   │   ├── middle.txt  # 保存初中知识点和先修依赖
    │   │   │   │   └── primary.txt  # 保存小学知识点和先修依赖
    │   │   │   ├── tests/  # 图谱测试
    │   │   │   │   └── test_math_graph.py  # 验证学段覆盖、概念和先修查询
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── __main__.py  # 命令行查询和导出覆盖清单
    │   │   │   ├── course_sections.json  # 保存课程章节与分类数据
    │   │   │   ├── coverage.md  # 记录知识图谱课标覆盖情况
    │   │   │   ├── high_school_checklist.md  # 核对高中知识点覆盖情况
    │   │   │   ├── knowledge_graph.py  # 解析课标，建立概念关系并计算先修路径
    │   │   │   └── README.md  # 介绍知识图谱引擎和数据格式
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── assessment.py  # 评估知识点掌握情况
    │   │   └── service.py  # 查询目标概念的直接先修和学习建议
    │   ├── learning/  # 教学策略与学习状态
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── context.py  # 定义讲解与引导上下文、教学材料和学习进度
    │   │   ├── emotional_support.py  # 判断情绪支持需求并组织回复
    │   │   └── guided_reply.py  # 检查引导式回答并生成修正提示
    │   ├── memory/  # 跨会话长期学习记忆
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── curator.py  # 整理归档提取稳定记忆
    │   │   ├── extractor.py  # 兼容手动整理历史归档的调用
    │   │   ├── forgetting.py  # 过期判断及容量淘汰
    │   │   ├── injection.py  # 选择需要注入当前会话的内容
    │   │   ├── learning.py  # 学习记忆读写、合并与召回计数
    │   │   ├── manager.py  # 管理本地记忆文件
    │   │   ├── mysql_manager.py  # 读写 MySQL 记忆
    │   │   ├── prompt.py  # 构建记忆相关提示词
    │   │   ├── recall_gate.py  # 判断召回需求及解析追问指代
    │   │   ├── reflection.py  # 筛选归纳材料、验证洞察来源
    │   │   ├── retrieval.py  # 同步向量、限定检索范围及多维评分
    │   │   ├── runtime.py  # 装配记忆运行环境
    │   │   ├── service.py  # 协调记忆存取与归档
    │   │   └── types.py  # 定义记忆配置和数据结构
    │   ├── mind_maps/  # 思维导图
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── messages.py  # 组织导图消息与链接
    │   │   ├── render.py  # 渲染导图内容
    │   │   ├── service.py  # 检索教材并生成导图
    │   │   └── storage.py  # 保存导图和解析访问路径
    │   ├── permissions/  # 角色权限
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── audit.py  # 记录授权判断和审计上下文
    │   │   ├── authorization.py  # 定义权限和资源，执行访问判断
    │   │   ├── catalog.py  # 维护角色、权限及菜单目录
    │   │   ├── identity.py  # 表示已认证用户及访问拒绝异常
    │   │   └── service.py  # 查询身份，管理角色、授权范围及成员关系
    │   ├── personalization/  # 个性化信息提取与注入
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── changes.py  # 档案变更、证据与遗忘处理
    │   │   ├── evidence.py  # 原话校验、临时要求过滤及隐式证据窗口
    │   │   ├── extractor.py  # 规则预筛与辅助模型 JSON 调用
    │   │   ├── injection.py  # 按当前会话组装教学背景与召回记录
    │   │   ├── jobs.py  # 后台转交已完成轮次、任务去重、租约与重试
    │   │   ├── schemas.py  # 参数约束和候选字段
    │   │   └── service.py  # 协调提取、历史迁移、记忆反思及索引同步
    │   ├── preferences/  # 教学偏好
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── repository.py  # 独立更新教学偏好及工作区字段
    │   │   ├── schemas.py  # 八项教学偏好及默认值
    │   │   └── service.py  # 按教学模式和题目难度选择偏好
    │   ├── quota/  # 用量额度及计费
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── bootstrap.py  # 初始化和校验计价规则
    │   │   ├── builtin_pricing.py  # 维护内置价格表
    │   │   ├── contracts.py  # 定义用量与配额协议
    │   │   ├── errors.py  # 表示额度拒绝和计费异常
    │   │   ├── management.py  # 管理策略、绑定和授予
    │   │   ├── models.py  # 映射计费和配额数据表
    │   │   ├── notifications.py  # 推送用量变更通知
    │   │   ├── operations.py  # 执行赠送、修复、对账和归档
    │   │   ├── policy.py  # 解析适用的额度策略
    │   │   ├── pricing.py  # 计算模型和工具成本
    │   │   ├── reaper.py  # 回收过期预留额度
    │   │   ├── reporting.py  # 上报计费用量
    │   │   ├── reservation.py  # 处理额度预留和结算
    │   │   ├── rollout.py  # 选择启用额度限制的用户和空间
    │   │   ├── service.py  # 协调额度查询及执行
    │   │   └── usage.py  # 记录和查询使用量
    │   ├── release_notes/  # 更新公告
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   └── service.py  # 管理版本公告及发布状态
    │   ├── retrieval/  # 教材 RAG 解析与检索
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── chunking.py  # 将教材按结构切块
    │   │   ├── citations.py  # 构建引文及出处
    │   │   ├── embedding_repository.py  # 保存分块向量
    │   │   ├── embeddings.py  # 生成文本向量
    │   │   ├── figures.py  # 提取教材插图并补充描述
    │   │   ├── mineru_client.py  # 提交和读取 MinerU 解析任务
    │   │   ├── pdf_ingestion.py  # 协调 PDF 导入
    │   │   ├── pdf_parts.py  # 拆分和合并 PDF 解析结果
    │   │   ├── pipeline.py  # 编排解析、分块和索引流程
    │   │   ├── README.md  # 说明教材解析、分块与检索流程
    │   │   ├── repository.py  # 记录索引任务和分块
    │   │   ├── rerank.py  # 对候选片段重排序
    │   │   ├── retrieval.py  # 组合检索结果与证据
    │   │   ├── search_repository.py  # 执行全文和向量查询
    │   │   └── terms.py  # 中文分词、关键词标准化以及 BM25 词频和长度统计
    │   ├── sessions/  # 会话与摘要
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── context.py  # 维护会话身份及本地上下文状态
    │   │   ├── incremental_summary.py  # 合并新增对话摘要
    │   │   ├── service.py  # 创建、查找、重命名和删除会话
    │   │   ├── summary.py  # 生成摘要及调度后台更新
    │   │   ├── title_text.py  # 清洗会话标题
    │   │   └── transcripts.py  # 保存和读取主会话记录
    │   ├── storage/  # 存储管理
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── policy.py  # 定义存储分区和限额规则
    │   │   ├── quota.py  # 预留、核销和释放存储额度
    │   │   ├── schemas.py  # 校验空间管理请求
    │   │   └── service.py  # 统计和核对账户存储用量
    │   ├── student_profile/  # 学生画像
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── repository.py  # 读取并保存学生档案
    │   │   ├── schemas.py  # 学段、年级、教材和学习背景约束
    │   │   └── service.py  # 校验本人陈述及年级标准化
    │   ├── users/  # 用户管理
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── cleanup.py  # 清理本地用户数据
    │   │   ├── errors.py  # 声明用户管理异常
    │   │   ├── purge.py  # 在事务中清理账户关联记录
    │   │   ├── repository.py  # 检查 ID 占用并统一个人空间标识
    │   │   ├── schemas.py  # 校验用户资料和管理请求
    │   │   └── service.py  # 创建用户、分配默认角色、修改密码和管理账号状态
    │   ├── workspaces/  # 工作空间
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── schemas.py  # 定义工作空间数据结构
    │   │   └── service.py  # 处理工作空间与成员管理
    │   └── __init__.py  # 声明 Python 包并按需导出公开接口
    ├── runtime/  # AI 智能体与模型运行时
    │   ├── agents/  # 智能体执行控制
    │   │   ├── coordinator/  # 主智能体
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── node.py  # 执行推理、选择工具并组织回复
    │   │   │   └── runtime.py  # 维护协调过程的运行上下文
    │   │   ├── workers/  # 子智能体协作
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── events.py  # 发布任务事件
    │   │   │   ├── lifecycle.py  # 管理状态转换、重试和资源预算
    │   │   │   ├── messaging.py  # 定义追加消息的输入和输出
    │   │   │   ├── protocol.py  # 定义工作命令及等待策略
    │   │   │   ├── results.py  # 定义结果、用量和错误结构
    │   │   │   ├── task_manager.py  # 管理并行任务、通知和等待
    │   │   │   └── transcripts.py  # 记录子智能体元数据及独立对话
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── execution.py  # 管理轮次预算、执行限制和终止条件
    │   │   ├── graph.py  # 组装 LangGraph 工作流和工具节点
    │   │   ├── llm_factory.py  # 创建主智能体、子智能体和辅助模型
    │   │   └── state.py  # 定义图状态
    │   ├── context/  # 上下文管理
    │   │   ├── compression/  # 上下文压缩
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── auto_compact.py  # 按预算自动生成摘要
    │   │   │   ├── context_collapse.py  # 折叠可归档的历史上下文
    │   │   │   ├── context_manager.py  # 选择并组合压缩策略
    │   │   │   ├── internal_context.py  # 区分内部信息和对外消息
    │   │   │   ├── message_integrity.py  # 修复工具请求与结果的配对
    │   │   │   ├── micro_compact.py  # 压缩可重建工具输出
    │   │   │   ├── session_compression.py  # 压缩会话记录
    │   │   │   ├── snip_compact.py  # 按消息区间精简历史
    │   │   │   └── tool_persistence.py  # 将过长工具结果持久化
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── conversation.py  # 组织历史对话
    │   │   └── tokens.py  # 估算消息与工具定义的令牌成本
    │   ├── mcp/  # MCP 接入
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   └── client.py  # 管理 MCP 客户端连接和工具调用
    │   ├── models/  # 模型适配与调用
    │   │   ├── adapters/  # 供应商适配器
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── deepseek.py  # 适配 DeepSeek
    │   │   │   ├── glm.py  # 适配 GLM
    │   │   │   ├── kimi.py  # 适配 Kimi
    │   │   │   ├── openai_compatible.py  # 封装 OpenAI 兼容协议
    │   │   │   └── qwen.py  # 适配通义千问
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── contracts.py  # 定义供应商、预设和路由参数
    │   │   ├── factory.py  # 创建模型和适配器
    │   │   ├── network.py  # 处理模型请求的网络参数
    │   │   ├── normalization.py  # 统一模型返回结构
    │   │   ├── registry.py  # 注册和查找模型供应商适配器
    │   │   ├── reporters.py  # 报告用量和调用事件
    │   │   ├── runtime.py  # 按预设执行请求、流式响应和重试
    │   │   ├── selection.py  # 根据任务选择模型配置
    │   │   ├── task_temperature.py  # 辅助任务独立温度配置和校验
    │   │   └── usage.py  # 统计令牌用量及归属
    │   ├── prompts/  # 提示词管理
    │   │   ├── templates/  # 各任务提示词模板
    │   │   │   ├── compression/  # 上下文压缩
    │   │   │   │   ├── auto_summary.md  # 自动上下文摘要提示词
    │   │   │   │   ├── collapse_summary.md  # 折叠上下文摘要提示词
    │   │   │   │   └── incremental_summary.md  # 增量摘要提示词
    │   │   │   ├── emotion/  # 情绪支持
    │   │   │   │   ├── route.md  # 判断情绪支持需求
    │   │   │   │   └── support.md  # 生成情绪支持回应
    │   │   │   ├── learning/  # 教学策略与学习状态
    │   │   │   │   ├── levels/  # 教学难度
    │   │   │   │   │   ├── advanced.md  # 进阶难度教学要求
    │   │   │   │   │   ├── beginner.md  # 基础难度教学要求
    │   │   │   │   │   └── intermediate.md  # 中等难度教学要求
    │   │   │   │   ├── modes/  # 教学模式
    │   │   │   │   │   ├── explain.md  # 规定讲解式教学行为
    │   │   │   │   │   └── socratic.md  # 规定引导式教学行为
    │   │   │   │   ├── policy.md  # 规定数学教学策略（对应版本）
    │   │   │   │   ├── policy.v1.1.md  # 规定数学教学策略（对应版本）
    │   │   │   │   ├── policy.v1.2.md  # 规定数学教学策略（对应版本）
    │   │   │   │   └── topic.md  # 注入教学主题信息
    │   │   │   ├── memory/  # 跨会话长期学习记忆
    │   │   │   │   ├── curate_request.md  # 处理记忆整理请求
    │   │   │   │   ├── curator.md  # 整理长期记忆
    │   │   │   │   └── inject.md  # 注入已召回学习记忆
    │   │   │   ├── personalization/  # 个性化信息提取与注入
    │   │   │   │   ├── extract.md  # 提取候选
    │   │   │   │   ├── inject.md  # 将内部资料转为教学策略
    │   │   │   │   ├── merge.md  # 比较新旧记忆
    │   │   │   │   ├── recall_gate.md  # 判断历史信息需求
    │   │   │   │   └── reflect.md  # 生成有来源的洞察
    │   │   │   ├── retry/  # 异常重试
    │   │   │   │   ├── continue_after_truncation.md  # 截断后继续生成提示词
    │   │   │   │   └── empty_response.md  # 空回复恢复提示词
    │   │   │   ├── runtime/  # AI 智能体与模型运行时
    │   │   │   │   └── exhaustion.md  # 处理执行预算耗尽
    │   │   │   ├── session/  # 会话提示词
    │   │   │   │   └── session_summary.md  # 会话摘要生成提示词
    │   │   │   ├── tool/  # 工具提示词
    │   │   │   │   └── tool_contract.md  # 约束智能体工具调用
    │   │   │   ├── coordinator.md  # 定义主智能体角色及执行规则（对应版本）
    │   │   │   ├── coordinator.v1.1.md  # 定义主智能体角色及执行规则（对应版本）
    │   │   │   ├── coordinator.v1.2.md  # 定义主智能体角色及执行规则（对应版本）
    │   │   │   ├── coordinator.v1.3.md  # 定义主智能体角色及执行规则（对应版本）
    │   │   │   ├── coordinator.v1.4.md  # 定义主智能体角色及执行规则（对应版本）
    │   │   │   ├── coordinator.v1.5.md  # 定义主智能体角色及执行规则（对应版本）
    │   │   │   ├── worker.md  # 定义子智能体角色及执行规则（对应版本）
    │   │   │   ├── worker.v1.1.md  # 定义子智能体角色及执行规则（对应版本）
    │   │   │   ├── worker.v1.2.md  # 定义子智能体角色及执行规则（对应版本）
    │   │   │   └── worker.v1.3.md  # 定义子智能体角色及执行规则（对应版本）
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── cache.py  # 缓存已加载模板
    │   │   ├── manager.py  # 按场景组装提示词
    │   │   ├── registry.py  # 注册模板和版本并定位文件
    │   │   ├── renderer.py  # 填充模板变量
    │   │   └── validator.py  # 检查模板声明和必需变量
    │   ├── security/  # 提示词注入与输出泄露防护
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   ├── audit.py  # 安全事件摘要记录
    │   │   ├── detector.py  # 独立语义风险分类
    │   │   ├── document_guard.py  # 教材片段检测与候选筛选
    │   │   ├── input_guard.py  # 用户输入初筛、条件式分类及拦截
    │   │   ├── output_guard.py  # 完整回复、秘密及提示词片段检查
    │   │   ├── policy.py  # 安全配置与限制
    │   │   └── rules.py  # 文本标准化与确定性风险规则
    │   ├── skills/  # 技能加载
    │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   └── loader.py  # 加载技能定义和子智能体配置
    │   ├── tools/  # 智能体可用工具
    │   │   ├── control/  # 智能体任务控制
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── snip_schemas.py  # 定义精简请求和结果
    │   │   │   ├── snip.py  # 精简指定对话区间
    │   │   │   ├── task_stop_schemas.py  # 定义停止命令和结果
    │   │   │   ├── task_stop.py  # 停止运行中任务
    │   │   │   └── worker.py  # 创建子智能体并向已有任务发送消息
    │   │   ├── execution/  # 执行工具
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── node.py  # 连接 LangGraph 与工具运行时
    │   │   │   ├── runtime.py  # 管理工具授权、执行、限流和结果
    │   │   │   └── safety.py  # 检查文件路径及工具操作范围
    │   │   ├── files/  # 文件读取
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   └── read.py  # 按权限和长度限制读取本地文件
    │   │   ├── learning/  # 教学策略与学习状态
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── document_search.py  # 搜索学生教材
    │   │   │   ├── knowledge_graph.py  # 查询知识图谱先修关系
    │   │   │   └── mind_map.py  # 调用思维导图服务
    │   │   ├── math/  # 数学计算
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   └── school.py  # 提供中学代数、几何、函数和统计计算
    │   │   ├── registry/  # 注册与发现
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── builtins.py  # 注册内置工具
    │   │   │   ├── catalog.py  # 按角色组装可用工具集合
    │   │   │   ├── config.py  # 解析工具策略和子智能体配置
    │   │   │   └── custom.py  # 加载自定义模块及插件
    │   │   ├── time/  # 时间工具
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   └── clock.py  # 读取当前时间
    │   │   ├── vision/  # OCR 和 VLM 图像处理
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── analyze_tool.py  # 暴露图像分析工具
    │   │   │   ├── batch.py  # 并行执行图片请求并保留部分结果
    │   │   │   ├── config.py  # 读取图像处理配置
    │   │   │   ├── contracts.py  # 定义图片请求、证据和错误结构
    │   │   │   ├── execution.py  # 估算多图轮次时限
    │   │   │   ├── imaging.py  # 预处理图像
    │   │   │   ├── input_resolver.py  # 解析会话中的上传路径
    │   │   │   ├── ocr.py  # 加载 OCR 模型并识别文字
    │   │   │   ├── providers.py  # 封装图像服务供应商
    │   │   │   ├── safety.py  # 校验文件类型、尺寸和像素限制
    │   │   │   ├── service.py  # 先执行 OCR，再结合原图与识别结果调用视觉模型
    │   │   │   └── vlm.py  # 调用视觉语言模型
    │   │   ├── web/  # 网页内容读取
    │   │   │   ├── __init__.py  # 声明 Python 包并按需导出公开接口
    │   │   │   ├── cache.py  # 缓存网页结果
    │   │   │   ├── config.py  # 读取网页工具参数
    │   │   │   ├── contracts.py  # 定义请求和响应结构
    │   │   │   ├── extractors.py  # 提取网页正文
    │   │   │   ├── fetch_tool.py  # 暴露网页读取工具
    │   │   │   ├── fetch.py  # 获取网页并处理重定向
    │   │   │   └── network_safety.py  # 检查目标地址及访问范围
    │   │   └── __init__.py  # 声明 Python 包并按需导出公开接口
    │   └── __init__.py  # 声明 Python 包并按需导出公开接口
    ├── __init__.py  # 声明 Python 包并按需导出公开接口
    ├── README.md  # 后端功能与源码职责索引
    ├── web.py  # Web 服务兼容启动入口
    └── worker.py  # Worker 兼容启动入口
```

## 其他后端相关目录

- migrations/versions/：MySQL 历史数据库迁移。
- scripts/：数据库初始化、迁移、维护和评测等辅助命令。
- skills/：可供运行时加载的技能定义。
- tests/：本地自动化测试。
- evaluation/：本地 Agent 评测相关代码和数据。
- deploy/、nginx/、Dockerfile、compose.yaml：服务部署及反向代理配置。
