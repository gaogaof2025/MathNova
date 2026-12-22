# MathNove WebUI（数启 · AI 数学导师）

MathNove 是面向数学学习的 AI 导师项目。本目录提供基于 React 和 TypeScript 的 Web 前端，通过 FastAPI 后端与教学 Agent、数学学习内容及用户管理服务交互。

## 主要功能

- **AI 数学导师** — 支持多轮对话、实时回复、数学公式和 Markdown 渲染，展示 Agent 执行及工具调用活动。
- **个性化教学** — 支持讲解模式和引导模式，结合当前学习主题、知识点及概念组织学习过程。
- **巩固与复习** — 查看知识点覆盖情况，标记待复习概念，基于已学习内容生成练习和理解检查。
- **学习资料** — 支持文件上传、学习文档管理及原始文档预览。
- **会话管理** — 提供历史会话、账户设置和学习偏好管理。
- **开发与系统管理** — 有权限的开发者和管理员可查看 Agent、工具、模型、MCP、Skill 等配置，并管理用户、角色及额度。

## 技术栈

| 类别 | 技术 |
| --- | --- |
| 前端框架 | React 18、TypeScript |
| 构建工具 | Vite |
| 路由 | React Router |
| 样式与组件 | Tailwind CSS、Radix UI、Lucide |
| 内容渲染 | React Markdown、KaTeX |
| 后端通信 | HTTP API、WebSocket |
| 测试 | Vitest、Testing Library |

## 本地开发

### 环境要求

- Node.js 22 至 24
- npm
- 已配置并启动的 MathNove FastAPI 后端

### 启动后端

在项目根目录准备 `.env`，填写模型 API Key 和数据库连接等配置。安装 Python 依赖并初始化数据库后，启动后端服务。

```bash
uv sync --frozen
uv run python main.py bootstrap-db
uv run python main.py serve
```

### 启动前端

```bash
cd webui
npm ci
npm run dev
```

浏览器访问 `http://127.0.0.1:5173`。Vite 默认将 `/api`、`/health` 和 `/ws` 代理到 `http://127.0.0.1:8765`。

如果后端使用其他地址，在 `webui/` 下复制 `.env.example` 为 `.env`，并修改配置。

```dotenv
NLP_API_URL=http://127.0.0.1:8765
```

## 页面入口

| 路径 | 用途 |
| --- | --- |
| `/` | AI 数学导师学习工作区 |
| `/login` | 用户登录 |
| `/developer` | 开发者管理工作区 |
| `/admin` | 系统管理概览 |

管理页面需要具备相应的开发者或管理员角色。学习工作区允许游客预览，受保护的操作需要登录。

## 构建与部署

在 `webui/` 目录运行：

```bash
npm run build
```

构建产物位于 `webui/dist/`，可由项目 FastAPI 服务提供，也可通过根目录的 Dockerfile 和 compose.yaml 完成容器化构建与部署。

## 代码检查与测试

```bash
npm run typecheck
npm run lint
npm run test
npm run build
```

## 目录结构

```text
webui/
├── public/           # 公共静态资源
├── src/
│   ├── app/          # 应用路由、布局及全局配置
│   ├── modules/      # 学生、认证、开发者、系统管理等模块
│   ├── platform/     # API、认证、实时通信与存储
│   ├── shared/       # 公共组件、类型和工具
│   └── tests/        # 前端测试配置
├── package.json
└── vite.config.ts
```
