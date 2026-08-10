# FinancialReport-Assistant

企业级「财报/研报」深度分析中台 —— 上传财报 PDF，自动解析并构建全文索引 + 向量索引 + 知识图谱，提供**带引用溯源**的多轮智能问答与多文档对比。

![Python](https://img.shields.io/badge/Python-3.11+-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-0.140-009688) ![React](https://img.shields.io/badge/React-18-61dafb) ![TypeScript](https://img.shields.io/badge/TypeScript-5.6-3178c6) ![Vite](https://img.shields.io/badge/Vite-6-646cff) ![DeepSeek](https://img.shields.io/badge/LLM-DeepSeek-4d6bfe)

## 📸 项目截图

<div align="center">

**工作台 · 项目管理**

![工作台](images/dashboard.png)

**文档上传与解析**

![文档上传](images/upload.png)

**智能问答 · 带引用溯源**

![对话](images/chat.png)

**多文档对比**

![财报对比](images/comparison.png)

</div>

## ✨ 功能特性

- **文档解析管线**：PDF 上传 → MinerU 解析（含表格/图片）→ 分层分块 → 双路索引（ES BM25 + Milvus 向量）→ 知识图谱（Neo4j）
- **RAG 智能问答**：意图分类 → 查询改写 → **复合问题自动分解** → 双路召回 + Reranker 精排 → DeepSeek 生成
- **引用溯源**：答案带 `[n]` 引用上标，点击直达 PDF 对应页；**切换会话后引用仍然有效**（后端持久化）
- **财务 KPI 结构化提取**：营收/利润/股东等指标带页码入库，数值类问题精确回答
- **多文档对比**：双栏 PDF 查看，同步滚动、缩放、一键适配宽度
- **企业级基建**：JWT 认证 + RBAC 项目隔离、Celery 异步任务队列、Redis 多级缓存、GPU 显存管理、过载保护、结构化审计日志

## 🏗️ 架构

```mermaid
flowchart TD
    subgraph Client["客户端"]
        FE["前端 React 18<br/>AntD 5 + Vite"]
    end

    subgraph Backend["后端"]
        BE["FastAPI :8000<br/>JWT 认证 + RBAC"]
        CL["Celery 异步任务<br/>解析 → 分块 → 建索引"]
    end

    subgraph Infra["基础设施"]
        ES[("Elasticsearch 8<br/>BM25 全文检索")]
        ML[("Milvus 2.4<br/>BGE-M3 向量")]
        N4[("Neo4j 5<br/>知识图谱")]
        RD[("Redis 7<br/>缓存 / 队列")]
    end

    DS["DeepSeek API<br/>LLM 生成"]
    GPU["BGE-M3 / bge-reranker<br/>GPU 加速"]

    FE <--> BE
    BE --> CL
    CL --> ES
    CL --> ML
    CL --> N4
    BE --> ES
    BE --> ML
    BE --> N4
    BE <--> RD
    BE <--> DS
    ML <--> GPU
```

## 📦 技术栈

| 层 | 技术 |
|----|------|
| 前端 | React 18 · TypeScript 5.6 · Vite 6 · Ant Design 5 · Zustand 5 · Tailwind CSS 3 · pdfjs-dist 4 |
| 后端 | Python 3.11+ · FastAPI · Celery · Pydantic 2 |
| 存储/中间件 | Elasticsearch 8 · Milvus 2.4 · Neo4j 5 · Redis 7（Docker Compose 编排） |
| AI 能力 | DeepSeek API · BGE-M3 嵌入 · bge-reranker-v2-m3 精排 · MinerU 文档解析 |

## 📁 目录结构

```
FinancialReport-Assistant/
├── src/                      # 后端源码
│   ├── api/                  # FastAPI 路由：auth / chat / documents / projects / admin / ws
│   ├── config/               # config.yaml · prompts.yaml · celery_config.py
│   ├── domain/services/      # RAG 链路：检索 · 重排 · KPI 提取 · 意图分类 · 会话记忆
│   ├── infrastructure/       # ES/Milvus/Neo4j/Redis 客户端 · 文件存储 · GPU · Prompt 管理
│   ├── prompts/              # Jinja2 Prompt 模板（v1 + _partials）
│   ├── schemas/              # Pydantic 模型
│   ├── tasks/                # Celery 任务：parse_pdf / chunk_document / index_document 等
│   └── app.py                # FastAPI + Celery 统一入口
├── frontend/                 # 前端源码（React + Vite）
│   └── src/                  # pages / components / stores / services / api
├── tests/                    # 后端测试（pytest）
├── frontend/tests/           # 前端测试（Vitest）
├── data/                     # 运行时数据：上传 PDF / 解析结果 / SQLite / 日志（gitignored）
├── docker-compose.yml        # Redis · ES · Milvus · Neo4j 一键编排
├── start-all.bat             # Windows 一键启动（可移植）
├── stop-all.bat              # Windows 一键停止
├── .env.example              # 环境变量模板（复制为 .env）
└── pyproject.toml            # 后端依赖与工具配置
```

## 🔧 环境要求

| 依赖 | 版本 | 说明 |
|------|------|------|
| Python | ≥ 3.11 | 后端运行环境 |
| Node.js | ≥ 18 | 前端构建 |
| Docker + Compose | 任意较新版本 | Redis/ES/Milvus/Neo4j 一键启动 |
| NVIDIA GPU | ≥ 6GB 显存 | BGE-M3 / reranker 向量模型（RTX 4050 实测通过）；无 GPU 可 CPU 运行但检索明显变慢 |

## 🚀 快速开始

### 1. 配置环境变量

```bash
cp .env.example .env     # Windows: copy .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY，并按需调整其他连接参数
```

### 2. 启动存储组件（Redis / Elasticsearch / Milvus / Neo4j）

```bash
docker compose up -d
```

### 3. 启动后端

```bash
python -m venv venv
# Windows: venv\Scripts\activate · Linux/macOS: source venv/bin/activate
pip install -e ".[dev]"      # 或 pip install -r requirements.txt
uvicorn src.app:fastapi_app --host 127.0.0.1 --port 8000
```

另开一个终端启动 Celery Worker（负责 PDF 解析/分块/建索引）：

```bash
venv\Scripts\activate
celery -A src.app:celery_app worker -Q celery --pool=solo --concurrency=1 -l INFO
```

### 4. 启动前端

```bash
cd frontend
npm install
npm run dev        # http://127.0.0.1:5173
```

> **Windows 一键启动**：直接运行 `start-all.bat`（含 Docker、GPU 模型预热、Celery、FastAPI、前端），`stop-all.bat` 一键停止。
> nginx 为**可选**（用于生产构建的托管/反向代理），未安装时脚本自动跳过，开发模式无需 nginx（Vite 已代理 `/api` 与 `/ws`）。

### 访问入口

| 服务 | 地址 |
|------|------|
| 前端 UI | http://127.0.0.1:5173 |
| FastAPI | http://127.0.0.1:8000 |
| API 文档 (Swagger) | http://127.0.0.1:8000/docs |
| 健康检查 | http://127.0.0.1:8000/api/v1/admin/health |
| Neo4j Browser | http://localhost:7474 |

## 🔑 环境变量

完整清单见 [`.env.example`](.env.example)，以下为关键项：

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `DEEPSEEK_API_KEY` | DeepSeek API 密钥（必填） | 无 |
| `DEEPSEEK_BASE_URL` | DeepSeek API 地址 | `https://api.deepseek.com` |
| `DEEPSEEK_MODEL` | 模型名 | `deepseek-chat` |
| `DEEPSEEK_FALLBACK_URL/KEY` | 可选：主地址故障时自动切换 | 空 |
| `SECRET_KEY` | JWT 签名密钥（生产必须随机 ≥32 字符） | 无 |
| `REDIS_URL` / `ES_URL` | Redis / Elasticsearch 连接 | `localhost` 默认端口 |
| `MILVUS_HOST` / `MILVUS_PORT` | Milvus 连接 | `localhost` / `19530` |
| `NEO4J_URI` / `NEO4J_USER` / `NEO4J_PASSWORD` | Neo4j 连接 | `bolt://localhost:7687` |
| `RERANKER_MODEL` | 精排模型名 | `BAAI/bge-reranker-v2-m3` |
| `MAGIC_PDF_ENABLED` | 启用 MinerU 视觉解析（需先下载模型） | `false` |
| `APP_DEBUG` / `LOG_LEVEL` | 调试与日志级别 | `false` / `INFO` |

变量名与 `src/config/config.yaml` 占位符 `${VAR:default}` 及代码 `os.getenv()` 一一对应；缺省时各组件自动使用 `config.yaml` 中的默认值。

## 🧪 测试

```bash
# 后端（512+ 用例）
pytest tests/

# 前端
cd frontend
npx tsc --noEmit        # 类型检查
npx vitest run          # 单元测试
```

## ❓ 常见问题

- **首次启动慢 / 需联网**：BGE-M3、bge-reranker 首次运行会从 HuggingFace 下载模型（数百 MB）。离线环境需提前在 `HF_HUB_OFFLINE=1` 下缓存模型（`hybrid_retriever` 已内置强制离线加载）。
- **MinerU 解析未生效**：默认 `MAGIC_PDF_ENABLED=false` 走降级解析；启用需先下载 MinerU 模型。
- **重启后需要重新登录**：更换 `SECRET_KEY` 后旧 Token 失效，属预期行为。
- **curl 测试中文乱码**：Windows Git Bash 的 curl 发送 GBK 字节，请用 Python 脚本或 PowerShell 测试。

## ⚖️ License

**Proprietary（私有）** —— 未经授权不得用于商业分发。仓库默认私有，如需开源请更换 LICENSE 后公开。
