# MathNova 后端架构

[项目启动](README.md) · [文件职责索引](server/README.md)

## 五个目录分别负责什么

| 目录 | 负责 | 代表性入口 |
| --- | --- | --- |
| interfaces | 解析 CLI、HTTP 和 WebSocket 输入，装配应用和请求依赖 | [应用工厂](server/interfaces/http/app.py) |
| application | 协调一次请求涉及的会话、事件、任务和持久化 | [网关服务](server/application/gateway/service.py) |
| modules | 实现账号、教学、教材、记忆、存储、额度等业务规则 | [教学上下文](server/modules/learning/context.py) |
| runtime | 执行智能体工作流，装配模型、提示词和工具 | [工作流](server/runtime/agents/graph.py) |
| infrastructure | 提供数据库、Redis、配置、日志和网络适配 | [配置入口](server/infrastructure/config/settings.py) |

## 消息从哪里经过

```mermaid
flowchart TD
    Input[HTTP 或 WebSocket] --> Session[验证会话与权限]
    Session --> Gateway[BackendGateway]
    Gateway --> Dispatch{轮次分派}
    Dispatch --> Local[进程内执行]
    Dispatch --> Redis[Redis 独立工作进程]
    Local --> Intent[意图分类节点]
    Redis --> Intent
    Intent --> Teaching[教学图]
    Intent --> Chat[闲聊节点]
    Intent --> Emotion[情感支持节点]
    Intent --> Safety[安全响应节点]
    Teaching --> Coordinator[主智能体]
    Coordinator --> Tools[工具调用与异步任务分派]
    Tools --> Coordinator
    Tools --> Worker[Worker 等待子图]
    Worker --> Coordinator
    Coordinator --> Events[轮次事件与记录]
    Chat --> Events
    Emotion --> Events
    Safety --> Events
    Events --> Gateway
    Gateway --> Client[客户端接收或回放]
```

1. [应用生命周期](server/interfaces/http/lifespan.py)负责创建网关并管理后台任务。HTTP 路由按业务注册，静态页面最后挂载。
2. [轮次执行器](server/application/turns/execution.py)处理执行状态、取消和事件。独立进程通过 Redis 消费轮次，子智能体则负责一次对话内的受派任务。
3. [主智能体节点](server/runtime/agents/coordinator/node.py)根据当前教学模式、历史和授权工具组织调用。[模板注册表](server/runtime/prompts/registry.py)读取配置指定的提示词版本。默认使用 Coordinator 1.5、Worker 1.3、教学策略 1.2。
4. 教材搜索从 [工具入口](server/runtime/tools/learning/document_search.py)进入检索服务。知识图谱从 [业务服务](server/modules/knowledge_graph/service.py)调用本地课程图谱。主会话和子智能体分别保存对话记录。

## LangGraph 节点与子智能体执行

[轮次路由图](server/runtime/agents/turn_graph.py)使用临时的轮次状态执行意图分类、教学、闲聊、情感支持或安全响应。教学分支调用[持久化教学图](server/runtime/agents/graph.py)，保留 MySQL Checkpointer。输入审核在进入轮次图前执行，输出审核和最终状态写入在轮次图结束后执行。

教学图中 Coordinator 与工具节点循环，带 join 的子智能体进入 Worker 等待子图。原 TaskManager 和 WorkerEventBus 继续管理任务、追加指令、并发、等待和取消。每个后台任务的实际模型与工具执行由[专业 Worker 子图](server/runtime/agents/workers/graph.py)中的 web_researcher、web_reader、visual_researcher 或 custom_worker 节点完成，完成事件由等待子图收集并交还 Coordinator。无需等待的任务按原异步事件机制恢复会话。

轮次路由及专业 Worker 子图的临时对象不写入 MySQL 检查点。教学消息和工具调用 ID 继续保存在原有检查点；进程内正在执行的异步子任务仍由现有超时和任务恢复机制处理。

## 账号与事务

注册请求通过 `POST /api/v1/auth/register` 提交 `username`、`password` 和选填的 `display_name`。确认密码由页面校验。认证服务复用用户创建逻辑，在单个事务内创建个人空间、成员关系和默认角色。用户名唯一索引处理并发冲突，重复注册返回 409。个人空间标识超过列宽时使用用户 UUID。

登录通过 `POST /api/v1/auth/login` 按用户名查找账号并验证状态和密码。成功后签发会话 Cookie，写操作沿用同源及 CSRF 校验。历史邮箱字段和审计表仅用于旧记录兼容和注销清理。

## 数据和配置边界

- MySQL 保存用户、角色、工作空间、对话和额度等主数据。主库由根目录 Alembic 迁移管理。
- 教材 PostgreSQL 连接和迁移由 [教材数据库模块](server/infrastructure/database/postgres/documents.py) 管理。文件对象由 [对象存储](server/modules/documents/object_store.py) 管理。
- [路径定义](server/infrastructure/config/paths.py)定位根目录。运行配置读取 `configs/agent_config.yaml` 和本地开发者覆盖文件。提示词模板和课标数据随各自的包定位。

## 新代码放在哪里

同一业务的规则、校验结构和查询放进对应模块，按需使用 `service.py`、`schemas.py`、`repository.py` 和 `errors.py`。HTTP 入口放在 `interfaces/http/routes/`，调用业务服务。跨模块的执行流程归入 `application/`。新增 AI 工具按功能归入 `runtime/tools/`，在工具注册表中声明，再设置对应使用权限。更新模块时同步维护文件索引和相关测试。

## 教学模式

当前教学模式仅支持讲解和引导。普通出题、复习、批改和错因分析通过对话完成。历史练习和复习会话读取时转换为讲解模式，专属评分状态及蓝图表留作历史数据。

## 个性化教学与跨会话记忆

### 回答前

Gateway 使用开发者指定的默认模型档案。HTTP 与 WebSocket 的学生消息不接受模型和思考开关。学段、年级、教材、已学内容和教学偏好按内部用户 ID 读取。学习记忆还必须匹配当前工作区。页面选择的 `explain` 或 `socratic` 决定本轮教学规则。当前请求优先于历史习惯，明确要求高于推断，匹配的模式与难度条件可覆盖通用默认值。年级只随本人陈述更新。

[上下文组装](server/modules/personalization/injection.py)读取学生档案、偏好和近期掌握证据。跨会话注入只查询同一学生及工作区内其他活跃会话的最新非空增量摘要。使用百炼 `text-embedding-v4` 的 1024 维向量做精确余弦比较，默认相似度至少 0.6 时仅选最高的一条。摘要向量按版本在进程内缓存，注入前再次检查摘要版本；无摘要、无命中或向量服务故障时，档案和偏好仍可用。

Coordinator 将最新匹配的会话摘要作为临时背景，结合学生画像与偏好进行教学。没有摘要或未达阈值时正常教学。

### 回答后

1. 成功学习轮次与只含轮次 ID 的通知一同写入 MySQL。后台在独立事务中创建提取任务并删除通知，按轮次去重。个性化任务表不可用时保留通知，恢复后自动补投，已保存的回复仍可正常读取。未完成、取消、情绪陪伴和安全分流不提取。任务只引用原始轮次，清除附件标记后读取学生文本和公开回答。后台调用不会延迟教学回答。后续轮次读取已提交的结果。
2. Gateway 和独立 Worker 从 MySQL 领取有期限的租约，同一学生按任务顺序应用学习轮次。进程重启可重新领取过期任务，原持有者不能提交。默认最多尝试 4 次，失败后保留任务类型、状态与错误类别。
3. 规则筛选后由全局 `qwen3.8-flash` 提取最多五项候选。只有学生原文中的连续引句能作为证据。画像与教学偏好按字段和条件去重。明确要求可立即更新。推断要求最近十轮至少三轮同向证据，置信度不低于 0.8。临时要求不持久化。
4. 历史自由文本记忆及迁移结构保留，旧提取、合并和反思任务已退役。历史画像和偏好仅在能与本人学习轮次逐字核对后迁入。
5. 学生可以在对话中更正或清除画像和偏好。原会话记录和压缩归档独立管理。注销沿用历史数据及向量清理流程。

[配置文件](configs/agent_config.yaml)的 `personalization` 节管理阈值与输出预算。`utility-flash` 与 `conversation-summary` 共用全局辅助模型，关闭思考与联网。增量摘要预算 512，提取 2048，召回门控 256。主模型和 Worker 不跟随辅助模型切换。

## 辅助任务温度与对话分流

进程内与 Redis Worker 共用意图分类、会话历史和教学准备流程。安全预检优先；日常闲聊和情绪陪伴均使用 support 路线保存，内部类型分别选择 0.8 与 0.6。意图分类与结构化提取默认 0.1，增量摘要 0.2。各温度在 configs/agent_config.yaml 的 utility_task_temperatures 中设置，逐次传给辅助模型，避免修改共享客户端。Redis 任务只传原始当前消息及安全提示，独立 Worker 在领取租约后读取该会话历史。


## 提示词注入防护

用户输入经过代码规则初筛，只有可疑内容调用 Qwen3.8-Flash 语义检测。确定攻击、检测异常及仍然可疑的请求被拒绝。现有紧急安全响应优先。

模型正文在后台完成审核后才公开发送。学生端的增量事件仅用于进度提示，候选文字和内部推理不进入增量消息。审核通过后再写入公开回复，日志仅记录安全原因和内容哈希。模型检测并不能穷尽所有攻击，因此工具权限仍由后端执行。

教材解析后逐片检查正文、标题及文件名，隔离可疑片段，不写入正常索引。历史片段逐个复扫，未审核片段由检索 SQL 阻断。普通教材检索、整章思维导图、重排及引用生成使用安全筛选。原始教材仍保留在受控存储。

教材混合检索使用 pgvector 余弦相似度与 BM25 词法排名，结合 RRF 融合和云端重排序。BM25 词频、逆文档频率及长度统计均限定在已授权、已审核的教材分块范围；默认 k1=1.2、b=0.75。
