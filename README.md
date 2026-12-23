# MathNova

MathNova 是一个数学学习平台。学生可以根据教材提问、练习、查看知识点的先修关系和生成思维导图。后端由 FastAPI、LangGraph 和数据库服务组成，前端使用 React 和 Vite。

## 从哪里开始

| 想了解的内容 | 入口 |
| --- | --- |
| 后端有哪些模块，每个文件负责什么 | [后端文件索引](server/README.md) |
| 一条消息如何进入模型、调用工具并返回 | [系统架构](ARCHITECTURE.md) |
| 如何设置模型、教学提示词和工具权限 | [运行配置](configs/agent_config.yaml) |
| 如何启动前端开发服务 | [前端说明](webui/README.md) |

## 本地启动

在项目根目录执行命令。需要 Python 3.11 或更新版本、uv、Node.js 22 和 MySQL。使用现有部署时，先确认目标数据库和运行配置。首次运行时参考 [.env-example.zh](.env-example.zh) 配置本地 `.env`，填写 `NLP_AGENT_DATABASE_URL` 和所选模型的 API 密钥。数据库连接使用 `mysql+aiomysql` 驱动。

```powershell
uv sync --frozen
npm.cmd --prefix webui ci
npm.cmd --prefix webui run build
uv run python main.py bootstrap-db
uv run python main.py serve
```

默认通过 [本地 Web 页面](http://127.0.0.1:8765/) 访问。HTTP 文档位于 [/api/docs](http://127.0.0.1:8765/api/docs)。开发时可在另一个终端执行 `npm.cmd --prefix webui run dev`。Linux 和 macOS 使用 `npm`。

| 命令 | 使用时机 |
| --- | --- |
| `uv run python main.py bootstrap-developer` | 创建首位开发者，按命令行提示设置登录信息 |
| `uv run python main.py chat` | 在终端发起聊天 |
| `uv run python main.py worker` | 配置 Redis 分派后运行独立工作进程 |
| `uv run python main.py bootstrap-documents` | 配置教材 PostgreSQL 连接后初始化教材库 |
| `uv run python -m zhishitupu --help` | 查看知识图谱查询参数 |

## 个性化教学

学生仍然在页面上选择讲解或引导。可以在对话中说「我读高一，以后讲公式请详细推导」「这道题只需要一个提示」或「请忘记我的年级」。也可以说「清空我的教学偏好」或「清除我的全部个人记忆」。长期要求在后台核对并入库，本轮要求由当前对话处理。界面调整只在当前页面生效。学生端不展示模型选择、内部画像、证据和学习记忆。

部署新版本时，先为主模型和 Worker 配置密钥，并设置 `QWEN_API_KEY` 供全局辅助模型使用。跨会话语义检索还需要 `NLP_AGENT_RAG_DATABASE_URL` 和 pgvector。升级前备份数据库，在启动新进程前依次运行 `uv run python main.py bootstrap-db` 和 `uv run python main.py bootstrap-documents`。第一条命令创建 MySQL 表、移除旧展示与模型偏好并补充计费规则，第二条命令创建 PostgreSQL 向量索引表。已有个人教学信息由后台逐步处理。

查看[个性化教学流程](ARCHITECTURE.md#个性化教学与跨会话记忆)、[代码索引](server/README.md#个性化教学)和[参数配置](configs/agent_config.yaml)。

## 学生账号

学生 ID 为 3～64 位字母或数字，全局唯一，大小写视为相同。密码为 8～128 位，注册时输入两遍。昵称留空时使用规范化后的 ID。账号创建后回到登录页面。管理员可以在用户管理中查看用户名并重置密码。

**老用户切换前**，管理员需要在用户管理中确认原有用户名并告知每位学生。学生使用该用户名和原密码登录，学习记录仍关联已有内部 UUID。

## 根目录导航

| 目录 | 内容 |
| --- | --- |
| [server](server/) | 后端接入、任务编排、业务模块、AI 运行时与基础设施 |
| [webui](webui/) | React 应用、前端测试和构建配置 |
| [configs](configs/)、[skills](skills/) | 声明式运行配置和技能定义 |
| [migrations](migrations/) | MySQL 迁移历史 |
| [scripts](scripts/) | 数据初始化、运维、验证和评测脚本 |
| [nginx](nginx/)、[Compose 配置](compose.yaml)、[Dockerfile](Dockerfile) | 反向代理、容器服务及镜像构建 |
| `deploy/`、`tests/`、`evaluation/`、`docs/` | 本地部署示例、测试、评测及补充资料，部分内容由 Git 忽略 |
| `.data/`、`logs/` | 运行数据与日志 |

## 验证

```powershell
uv run ruff check server scripts main.py migrations
uv run pytest scripts server/modules/knowledge_graph/engine/tests
npm.cmd --prefix webui run test
docker compose config --quiet
```

数据库集成测试使用已迁移的独立测试库。将 `NLP_AGENT_DATABASE_URL` 和 `MATHNOVA_TEST_DATABASE_URL` 指向该库后可运行并发注册测试。项目本地的 `tests/` 提供更多依赖 MySQL、Redis 和 Web 服务的集成场景。
