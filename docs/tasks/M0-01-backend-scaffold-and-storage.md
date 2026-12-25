# 工单 M0-01：后端脚手架、8 表迁移、DeepSeek Flash 客户端与样例教材（V1.1）

- **所属阶段**：Phase 0
- **前置依赖**：无
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`（V1.1）

---

## 1. 任务目标

在 `backend/` 下搭建干净、可测试的 FastAPI + SQLite (`aiosqlite` + 轻量迁移 + WAL 短事务) + DeepSeek (`deepseek-flash` 显式思考控制 + 统一单次纠错流水线) 基础设施，并准备 2 份不同主题的简洁演示样例教材，为 Phase 1 全部模块打牢底座。

---

## 2. 具体交付清单

1. **项目配置与环境变量**：
   - `backend/pyproject.toml`（`uv` 管理，Python `>=3.12`，依赖：`fastapi`, `uvicorn[standard]`, `pydantic>=2.8`, `pydantic-settings`, `aiosqlite`, `openai`, `pymupdf4llm`, `python-multipart`；开发依赖：`pytest`, `pytest-asyncio`, `httpx`, `ruff`）。
   - `backend/.env.example`：
     - `LLM_API_KEY=`
     - `LLM_BASE_URL=https://api.deepseek.com`
     - `LLM_MODEL=deepseek-flash`
     - `LLM_PLANNER_MODEL=`
     - `LLM_DAG_THINKING=false`
     - `DATABASE_PATH=data/runtime/tutor.db`
     - `CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000`
2. **配置与数据库层（8 张核心表 + `schema_migrations`）**：
   - `backend/app/config.py`：基于 `pydantic-settings` 加载配置，无真实 Key 时服务仍可正常启动并在 `/api/v1/health` 标注 `llm_configured: false`。
   - `backend/app/storage/migrations.py` & `backend/app/storage/database.py`：
     - 连接初始化统一执行 `PRAGMA foreign_keys = ON`、`PRAGMA busy_timeout = 5000`，非 `:memory:` 文件库额外启用 `PRAGMA journal_mode = WAL`、`PRAGMA synchronous = NORMAL`。
     - 实现轻量顺序版本迁移 `run_migrations(conn)`（维护 `schema_migrations` 表，基线 `version = 1`），**100% 严格落实 `docs/architecture.md` 第 2.2 与 2.3 节的全部 8 张业务表、字段、唯一约束与索引**（`courses`, `mastery_paths`, `kp_states`, `sessions`, `teaching_turns`, `messages`, `quiz_interactions`, `learning_evidence` + 含 `uq_active_quiz_per_thread` 与 `uq_scoring_evidence_per_assessment`）。
     - 提供短事务辅助上下文管理器（注释明确禁止在写事务内等待 LLM 调用）。
3. **DeepSeek (`deepseek-flash`) 客户端与统一单次纠错流水线**：
   - `backend/app/engine/llm_client.py`：
     - 定义 `LLMCallOptions(thinking: bool = False, temperature: float | None = 0.2, max_tokens: int = 2048, json_mode: bool = False)`、`LLMResult`（携带耗时、重试次数、模型名、finish_reason 等统计）与抽象协议 `LLMClient`（便于注入 `FakeLLMClient`）。
     - 默认实现 `OpenAICompatLLMClient`：依据 `options.thinking` 传入 `extra_body={"thinking": {"type": "enabled" if options.thinking else "disabled"}}`；思考模式下不强制传无效的 `temperature`。
     - 实现统一方法 `complete_json(messages, schema_model, options, domain_validator=None) -> tuple[T, LLMCallMetrics]`：
       1. 检查空响应、全空白字符串（DeepSeek JSON Mode 已知现象）与 `finish_reason == "length"` 截断；
       2. `extract_json_payload()` 剥离代码围栏并提取首个平衡 JSON 对象；
       3. Pydantic 校验 + 可选 `domain_validator(obj)` 领域校验；
       4. 任一步骤失败时，附带具体错误反馈执行**至多 1 次统一纠错重试**（严禁外层嵌套二次重试）；仍失败抛出明确 `StructuredOutputError`。
     - 实现 `stream_text(messages, options) -> AsyncIterator[str]`。
4. **FastAPI 应用入口与样例教材**：
   - `backend/app/main.py`：lifespan 执行迁移、配置 CORS、挂载 `GET /api/v1/health`（返回 `{status, llm_configured, model, db_version}`）与 `GET /api/v1/samples`。
   - `backend/data/samples/` 下提供 **2 份不同学科/主题的精简样例教材**（每份约 1200–1800 字，含清晰递进小节与少量 LaTeX 公式，用于验证动态拆解差异性）：
     - `neural_network_intro.md`（线性模型 → 激活函数与单个神经元 → 损失函数与梯度下降）
     - `linear_equation_intro.md`（等式性质 → 去括号与移项 → 一元一次方程应用题）
   - `backend/scripts/smoke_deepseek.py`：可选手动真实 API 烟雾脚本（仅在开发者手动运行且配置了 `LLM_API_KEY` 时调用，不纳入默认 `pytest`）。
5. **自动化测试 (`backend/tests/test_foundation.py`)**：
   - 验证 `run_migrations()` 幂等性、8 张业务表 + `schema_migrations` 存在、外键生效、以及 `uq_active_quiz_per_thread` / `uq_scoring_evidence_per_assessment` 唯一索引真正拦截重复记录；
   - 验证 `GET /api/v1/health` 与 `GET /api/v1/samples`；
   - 验证 `complete_json` 对全空白响应、代码块包裹 JSON、Pydantic 校验失败、domain_validator 失败触发**恰好 1 次**纠错重试，以及二次失败抛出 `StructuredOutputError`。

---

## 3. 禁止事项

- 禁止引入 LangChain、LangGraph、Redis 等未批准依赖。
- 禁止把真实 API Key 写入仓库或测试。
- 禁止在单测中发起真实公网请求。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv sync
uv run ruff check .
uv run pytest
```
