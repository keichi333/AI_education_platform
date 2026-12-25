# 工单 M0-01：后端工程脚手架、SQLite 迁移、DeepSeek 客户端与样例教材

- **所属阶段**：Phase 0
- **前置依赖**：无
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`

---

## 1. 任务目标

在 `backend/` 下搭建干净、可测试的 FastAPI + SQLite (`aiosqlite`) + DeepSeek(OpenAI 兼容) 异步客户端基础设施，并准备 1 份简洁的演示样例教材文件，使后续所有领域与引擎开发具备统一底座。

---

## 2. 具体交付清单

1. **项目配置与环境变量**：
   - `backend/pyproject.toml`（使用 `uv` 管理，Python `>=3.12`，依赖：`fastapi`, `uvicorn[standard]`, `pydantic>=2.8`, `pydantic-settings`, `aiosqlite`, `openai`, `pymupdf4llm`, `python-multipart`；开发依赖：`pytest`, `pytest-asyncio`, `httpx`, `ruff`）。
   - `backend/.env.example`（包含 `LLM_API_KEY=`, `LLM_BASE_URL=https://api.deepseek.com`, `LLM_MODEL=deepseek-chat`, `LLM_PLANNER_MODEL=`, `DATABASE_PATH=data/runtime/tutor.db`, `CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000`）。
2. **配置与数据库层**：
   - `backend/app/config.py`：基于 `pydantic-settings` 读取 `.env`，未设置真实 key 时允许服务启动（并在 `/api/v1/health` 标注 `llm_configured: false`）。
   - `backend/app/storage/database.py`：封装 `aiosqlite` 连接管理、外键开启（`PRAGMA foreign_keys = ON`）与幂等建表函数 `init_db()`，**表结构必须 100% 严格匹配 `docs/architecture.md` 第 2 节的 6 张表**（`courses`, `mastery_paths`, `kp_states`, `sessions`, `messages`, `quiz_interactions`, `learning_evidence`）。
3. **DeepSeek OpenAI 兼容客户端**：
   - `backend/app/engine/llm_client.py`：
     - 定义抽象协议 `LLMClient`（方便单测注入 `FakeLLMClient`）与默认实现 `OpenAICompatLLMClient`。
     - 实现 `extract_json_payload(raw: str) -> str`（剥离 ````json ... ```` 围栏、截取首个平衡 JSON 对象）与 `complete_json(messages, schema_model, temperature=0.2, max_tokens=2048)`：自动用 Pydantic 校验，失败时附带校验报错自动重试 1 次。
     - 实现 `stream_text(messages, temperature=0.4, max_tokens=4096) -> AsyncIterator[str]`。
4. **FastAPI 应用入口**：
   - `backend/app/main.py`：创建 FastAPI 实例、配置 CORS、lifespan 初始化数据库、挂载 `GET /api/v1/health` 与 `GET /api/v1/samples`。
5. **样例教材文件（纯文本输入素材，严禁代码内写死拆解）**：
   - `backend/data/samples/neural_network_intro.md`：一份约 1200–1800 字、结构清晰、含 3 个自然递进小节与少量 LaTeX 公式的中文精简教材（例如：线性模型与权重 → 激活函数与单个神经元 → 损失函数与梯度下降直觉），仅供测试/演示导入。
6. **自动化测试**：
   - `backend/tests/test_foundation.py`：覆盖 `init_db()` 建表与外键生效、`GET /api/v1/health`、`GET /api/v1/samples`、以及 `extract_json_payload` + `complete_json` 失败自动重试 1 次的单元测试（使用 Fake client，禁止访问公网）。

---

## 3. 禁止事项

- 禁止引入 LangChain、LangGraph、SQLAlchemy 重量级 ORM 复杂配置、Redis 等未批准依赖。
- 禁止把真实 API Key 写入任何文件。
- 禁止修改 `references/` 下的任何文件。

---

## 4. 验收命令（交付前必跑且全绿）

在 `backend/` 目录下运行：
```powershell
uv sync
uv run ruff check .
uv run pytest
```
并在汇报中列出新增文件清单与命令输出摘要。
