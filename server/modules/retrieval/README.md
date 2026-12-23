# 学习文档的解析与分块

Web 后端从 RustFS 读取已保存的学习文档，在后台生成可追溯的文本块和向量。源文件仍供右栏预览和下载。

## 本地启用

在项目根目录的 `.env` 中配置后台解析。主开关开启后，后台会处理已有和新上传的学习文档。

```dotenv
NLP_AGENT_RAG_INGESTION_ENABLED=true
NLP_AGENT_RAG_EMBEDDING_ENABLED=false
NLP_AGENT_RAG_EMBEDDING_API_KEY=
NLP_AGENT_MINERU_API_TOKEN=
NLP_AGENT_MINERU_MAX_PAGES_PER_PART=200
NLP_AGENT_RAG_IMAGE_CAPTION_ENABLED=false
```

Markdown 在本地解析。PDF 会发送给 MinerU 云服务，需要填写自己的 MinerU API Token。插图描述开关控制是否把可读取的插图及相邻文字发给项目配置的视觉模型。关闭后仍会保留插图，PDF 文字识别、表格和公式解析仍由 MinerU 执行。

在项目根目录的 PyCharm 终端执行 `uv run main.py bootstrap-documents`，将项目配置的 PostgreSQL 数据库更新到最新表结构。这条命令可以重复执行。用原启动方式重启 Web 后端，单独运行 Web 服务的命令是 `uv run main.py serve`。分词器首次加载需要下载官方 `cl100k_base` 词表，之后会复用本机缓存。

在右栏上传一份有正文的 Markdown，可以看到状态从等待解析变为已分块，并显示块数。PDF 处理失败时会显示原因，修正配置并重启后可点“重试”。改变插图描述设置后，可对指定文件点“重新解析”。

## 超长 PDF 怎样解析

后端读取 PDF 的实际页数，按 `NLP_AGENT_MINERU_MAX_PAGES_PER_PART` 决定提交方式。默认 200 页以内整份提交。一本 450 页的教材会在本地拆出第 1–200、201–400 和 401–450 页，依次作为独立的 PDF 发给 MinerU。原书仍然是右栏里的一份文档，上传入口的单文件大小上限为 64 MiB。

分片计划首次生成时写入 PostgreSQL 的 `rag_pdf_parts`。每片验证通过的返回包保存在 RustFS 的版本目录下，例如 `parts/000002/mineru.zip`。服务重启或点击重试后，已完成的片可以直接复用。修改页数设置对之后新建的分片计划生效。

所有分片就绪后，后端按原书页序合并正文，重新计算行号，把可匹配的局部页码换算成原书页码。同名插图按图片内容区分。完整的 `parsed.md` 和 `enhanced.md` 生成后，再对全书做一次文本分块，统一发布到 `rag_chunks`。例如第二片第 3 页引用的是原书第 203 个 PDF 页面。

## 向量化入库

本地 PostgreSQL 服务需要提供 pgvector。执行 `uv run main.py bootstrap-documents` 会启用学习文档数据库的 `vector` 扩展并更新表结构。应用账号没有启用扩展的权限时，可以先在学习文档数据库里以数据库管理员身份执行 `CREATE EXTENSION IF NOT EXISTS vector`。

将 `NLP_AGENT_RAG_INGESTION_ENABLED` 和 `NLP_AGENT_RAG_EMBEDDING_ENABLED` 设为 `true`，在 `NLP_AGENT_RAG_EMBEDDING_API_KEY` 填入可调用中国内地百炼 `text-embedding-v4` 的 Key，然后重启 Web 后端。向量化 Key 留空时使用 `QWEN_API_KEY`。向量服务接收文本块正文，返回 1024 维向量，每个请求最多包含 10 个文本块。启动后，已完成分块的旧文档和新文档都会进入处理队列。

右栏显示向量化进度。处理失败时点击“重试向量化”，成功保存的批次可以继续复用。删除文档或重新分块时，旧分块的向量随分块一起删除。

在 pgAdmin 连接学习文档数据库后，可以用下面的 SQL 查看每份文档的向量化进度。

```sql
SELECT d.filename, v.chunk_count, v.embedding_count,
       v.embedding_status, v.embedding_error
FROM rag_documents AS d
JOIN rag_index_versions AS v ON v.document_id = d.id
ORDER BY d.created_at DESC;
```

`rag_chunk_embeddings` 按 `version_id` 和 `ordinal` 关联 `rag_chunks`，其中 `model` 记录向量模型，`embedding` 存储 `vector(1024)`。

## 导师检索教材

先执行 `uv run main.py bootstrap-documents` 更新学习文档的 PostgreSQL 表结构，然后在项目根目录的 `.env` 配置：

```dotenv
NLP_AGENT_RAG_RETRIEVAL_ENABLED=true
NLP_AGENT_RAG_RERANK_URL=https://api.siliconflow.cn/v1/rerank
NLP_AGENT_RAG_RERANK_MODEL=BAAI/bge-reranker-v2-m3
NLP_AGENT_RAG_RERANK_API_KEY=
```

上面是硅基流动的配置。填入硅基流动 API Key 后重启 Web 后端。使用百炼时，将重排地址和模型留空，填写百炼华北 2（北京）的 `NLP_AGENT_RAG_RERANK_WORKSPACE_ID`。百炼的重排 Key 留空时依次使用 `NLP_AGENT_RAG_EMBEDDING_API_KEY` 和 `QWEN_API_KEY`。新分块会同步写入关键词索引，Web 启动后会给已有分块分批补建索引。

导师需要教材依据时调用 `search_learning_documents`。默认范围是当前账号在当前工作区上传的教材。明确指定书名或页码时，工具先按这些条件过滤。关键词分支使用 BM25 排序，向量分支使用 pgvector 余弦相似度。词法分词沿用 Jieba 和英文词元；保留 GIN 全文索引作候选筛选，BM25 根据精确词频、授权查询范围内的词项文档频次、平均分块长度评分。默认 k1=1.2、b=0.75。为保留书名及章节匹配优先级，词频和长度计算使用书名 3 倍、章节 2 倍、正文 1 倍的词元流。安全隔离片段及其他用户、工作区的教材不参与 BM25 统计。迁移 0009_bm25 回填已有安全片段的词频和长度，不重新生成向量。

两路各取 10 块，RRF 合并去重后，最多 10 块和问题一同发送给配置的云端重排模型。收到分数后先保留至少 0.3 的结果，再取最多 5 块，正文预算为 2,500 个估算 tokens。云端重排不可用时使用本地 RRF 顺序，保留余弦相似度或有效关键词覆盖率至少 0.3 的块。关键词检索可独立工作。

导师引用片段时，后端把本轮有效的证据编号换成书名、章节和页码组成的链接。点击 PDF 出处时，有已知页码的链接会定位到原书页面。

用同一组标注对比 RRF 排名和最终重排。创建一个 JSON 数组，每项填写问题和正确块的 `document_id`、`ordinal`（块序号从 0 起）。

```json
[{"query":"异分母分数为什么要通分","expected":[{"document_id":"00000000-0000-0000-0000-000000000001","ordinal":0}]}]
```

在项目根目录执行下方命令。账号和工作区用于限制可查的教材。报告列出每题的 Recall@5、首个正确块排名、检索耗时以及成功使用云端重排的题数。评测会将标注问题和候选片段发送至配置的云端重排服务。

```powershell
uv run python -m scripts.evaluate_rag_retrieval cases.json --user 账号ID --workspace 工作区ID
```

## 从文件到文本块

| 文件 | 职责 |
| --- | --- |
| `pipeline.py` | 读取原件，推进后台任务，保存解析产物，调用分块器并一次性发布整份文档的结果。 |
| `mineru_client.py` | 提交 PDF、轮询结果并解包 Markdown 和插图。有可靠的内容匹配时记录 PDF 的印刷文件页序，从 1 起算。 |
| `pdf_parts.py` | 读取真实页数、提取指定范围的 PDF 页面，并将局部 Markdown、插图和页码合并。 |
| `pdf_ingestion.py` | 按保存的页码范围提交、轮询、缓存分片，并在完成后生成全书 Markdown。 |
| `figures.py` | 处理正文引用的本地插图、内嵌图片及可选的视觉模型描述。相同图片按内容摘要复用。独立 Markdown 引用的外部链接不会自动下载。 |
| `chunking.py` | 保留标题层级和来源行号，按小节拆分中英文正文，处理表格、公式及代码块。 |
| `repository.py` | 在 PostgreSQL 中领取任务、续租、重试和保存分块。文档删除后，外键级联删除任务和分块。 |
| `embeddings.py` | 分批向百炼请求向量，并处理接口错误。 |
| `embedding_repository.py` | 领取向量化任务，保存每批向量、进度和失败状态。 |
| `search_repository.py` | 校验查询范围，用 PostgreSQL 执行关键词和向量检索，并补建旧分块的全文索引。 |
| `retrieval.py`、`rerank.py` | 合并两路候选，调用配置的云服务重排并按分数筛选教材片段。 |

正文以 384 tokens 为目标，每块正文最多 512 tokens。该上限包含重叠内容。相邻块可以保留同一小节内最多 48 tokens 的完整尾句。短小节直接保留，超长单句才会继续拆开。中英文使用同一个分词器计算，页码和标题单独存作元数据。未来接入 embedding 模型时，应按该模型的实际分词器核对送入模型的完整输入长度。

RustFS 的 `documents/<文档ID>/parsed/<版本ID>/` 前缀保存 `parsed.md`、`enhanced.md` 和提取的图片。PDF 还保存 MinerU 返回包，供重新分块时复用。`rag_index_versions` 保存处理状态，`rag_chunks` 保存按 `ordinal` 排序的块正文、token 数、标题路径、行号、可定位的 PDF 页码和图片引用。行号对应 `enhanced.md`，页码为空表示没有可靠的页码匹配。

例如，在学习文档 PostgreSQL 库中用这条查询核对某份文档。将参数替换为该文档的 UUID。

```sql
SELECT c.ordinal, c.heading_path, c.page_start, c.page_end,
       c.line_start, c.line_end, c.token_count, c.content
FROM rag_index_versions AS v
JOIN rag_chunks AS c ON c.version_id = v.id
WHERE v.document_id = '<文档 UUID>' AND v.status = 'ready'
ORDER BY c.ordinal;
```
