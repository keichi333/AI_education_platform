# 工单 M5-02A（含 R1 语义向量升级）：模块 02 学习记忆 — 本地 Embedding 语义向量 + SQLite FTS5 混合情景召回

- **所属阶段**：Phase 5（第 2 个模块 · 02 学习记忆，纯后端工单，零前端改动）
- **负责方**：后端 Codex（执行官）
- **前置依赖**：`M5-01A` 已验收提交（`25b2af4`）；详细设计见 [docs/architecture-v5.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/architecture-v5.md) 第 3 节
- **核心目标**：在已有 `M5-02A` FTS5 骨架之上，正式引入轻量本地 ONNX 中文 Embedding 模型（`fastembed` + `BAAI/bge-small-zh-v1.5`，同时支持兼容 OpenAI `/embeddings` 远端接口），将 `float32` 向量以 `BLOB` 直接存入 SQLite `memory_entries`，实现真正的**跨学科语义召回**（零字面重合也能联想有效类比与顽固误解），同时修复 FTS5 兜底路径的连续中文无空格长句切分问题。

---

## 1. 严守红线（交付否决项）

1. **轻量零外部服务**：仅新增 `fastembed`（ONNX Runtime，绝不引入 PyTorch、Chroma、Milvus、Qdrant Server 或 LangChain），所有向量直接存于 SQLite `memory_entries.embedding_blob`。
2. **短事务铁律**：所有 Embedding 推理（本地 ONNX CPU 线程或远端 HTTP）**必须在 SQLite 写/读事务之外完成**，严禁持有 SQLite 锁等待向量计算或模型下载。
3. **隐私先过滤后向量化**：文本先经 `_PRIVATE` 敏感正则检查，命中受限信息（`expected_answer` / `rubric` / `api_key` / `sk-...` 等）直接丢弃，**绝不送入 Embedding 模型，绝不落库，绝不召回**；`ProfileRepository.reset_profile()` 必须同步清空 `memory_entries`（含向量）与 `memory_entries_fts`。
4. **离线单测零网络依赖**：`pytest` 运行期间**绝不触发真实模型下载或外网请求**（测试环境注入确定性 Fake Embedder 或 `embedding_provider="disabled"`），且生产模式下若模型加载/推理失败必须优雅降级返回 `None` 并切至 FTS5 兜底，绝不阻塞主线教学。
5. **纯后端范围**：不修改 `frontend/` 下任何文件，不破坏既有公开 DTO。

---

## 2. 具体升级范围与文件清单

### 2.1 依赖与配置（`backend/pyproject.toml`、`backend/app/config.py`、`backend/.env.example`）
- 在 `backend/pyproject.toml` 新增 `"fastembed"`（执行 `uv sync` 更新锁文件）。
- 在 `backend/app/config.py` 的 `Settings` 新增可选配置项（全部带合理默认值）：
  - `embedding_provider: Literal["local", "openai", "disabled"] = "local"`
  - `embedding_model: str = "BAAI/bge-small-zh-v1.5"`
  - `embedding_api_key: SecretStr = SecretStr("")`
  - `embedding_base_url: str = ""`
  - `embedding_cache_dir: str = "data/runtime/models"`（在 `resolve_local_settings` 中解析相对 `BACKEND` 路径）
- 同步在 `.env.example`（根或 `backend/.env.example` 按仓库现状）补充注释说明，不写任何真实 Key。

### 2.2 新增轻量 Embedding 客户端（`backend/app/engine/embeddings.py`）
- 提供纯函数工具：
  - `pack_vector(vec: Sequence[float]) -> bytes` / `unpack_vector(blob: bytes) -> tuple[float, ...]`（`struct` 小端 `float32` 紧凑编解码）；
  - `cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float`（纯 Python + `math`，零范数返回 `0.0`）。
- 提供 `EmbeddingClient`：
  - 构造接收 `provider`, `model`, `cache_dir`, `api_key`, `base_url`（或从 `Settings` 创建 `EmbeddingClient.from_settings(settings)`）；
  - `async def embed(self, text: str) -> list[float] | None` 与 `async def embed_many(self, texts: list[str]) -> list[list[float] | None]`：
    - 先检查空白与 `_PRIVATE`，不合法直接返回 `None`；
    - `provider == "disabled"`：立即返回 `None`；
    - `provider == "local"`：使用 `threading.Lock` 线程安全懒加载 `fastembed.TextEmbedding(model_name=self.model, cache_dir=self.cache_dir)`，通过 `asyncio.to_thread` 执行推理并归一化为 `list[float]`；
    - `provider == "openai"`：通过已有 `openai.AsyncOpenAI` 调用 `/embeddings`（加 `asyncio.timeout(10)`）；
    - 任何异常（断网、模型下载失败、超时）捕获并安全返回 `None`，绝不抛向主流程。
- 在 `backend/app/main.py` / 服务装配处创建单一共享 `EmbeddingClient`（或在 `database_path == ":memory:"` 且未显式指定 provider 时允许外部测试注入 fake embedder），注入 `MemoryService`、`BranchRepository`、`Evaluator` / `MemoryRepository`。

### 2.3 迁移 `007_memory_fts5.sql` 扩展向量列
- 因 `M5-02A` 尚未提交，直接在 `backend/app/storage/007_memory_fts5.sql` 的 `memory_entries` 表中增加两列：
  - `embedding_blob BLOB`
  - `embedding_dim INTEGER NOT NULL DEFAULT 0`
- 保留 `memory_entries_fts` 虚表不变。

### 2.4 `memory_repo.py` 语义 + 字面混合召回与中文 FTS5 修复
1. **`upsert_memory_entry(...)`** 新增可选参数 `embedding: Sequence[float] | None = None`：
   - 若提供非空 `embedding`，同时写入 `embedding_blob = pack_vector(embedding)` 与 `embedding_dim = len(embedding)`（复发更新同 `tag` 时也同步刷新向量）。
2. **`retrieve_episodic_memories(...)`** 新增可选参数 `query_embedding: Sequence[float] | None = None`（及可调 `min_similarity: float = 0.45`）：
   - **FTS5 词元提取修复（兜底 + 精确加权）**：
     - 对长度 `>= 4` 的连续中文片段（`[\u3400-\u9fff]{4,}`），切分滑动 3 字中文 trigram（`word[i:i+3]`，去重、过滤常见无意义虚词三元组如 `为什么`/`是什么`/`能不能`/`会不会`/`怎么样`/`有没有`/`可以吗`/`的时候`/`里面的`/`这句话`，控制总短语上限约 20 个并优先保留查询开头 `kp.name` 词元）；
     - 保留 3 字中文词与英文/数字词精确匹配，以及 2 字短词 `LIKE` 回退；
   - **语义主路径（当 `query_embedding` 非空时）**：
     - 读取最近至多 500 条满足 `embedding_dim == len(query_embedding)` 且排除本节点冗余 `branch_takeaway` 的候选行；
     - 逐条过 `_PRIVATE` 复核并计算余弦相似度 `sim = cosine_similarity(query_embedding, unpack_vector(row["embedding_blob"]))`；
     - 过滤 `sim < min_similarity` 的低相关噪音；若某条同时也被 FTS5 字面命中，给予温和精确加分（如 `+0.10`）；
     - 综合复发与跨课权重排序：`(sim + lexical_bonus) * (1 + 0.15 * min(reoccurred_count - 1, 4) + 0.10 * cross_course)`；
     - 若语义命中不足 `limit` 条，仅用 FTS5 精确命中按原逻辑补齐至多 `limit` 条；
   - **无向量兜底路径（当 `query_embedding is None`）**：直接走修复后的 FTS5 中文滑动 trigram + 短词 `LIKE` 召回，保证离线与降级场景零退化。

### 2.5 四大写入点与读取点在事务外预计算向量
- **`backend/app/engine/evaluator.py`**：在进入写事务前（或若 `misconception` 已知则先在事务外调用 `embedder.embed(f"{kp.name} {misconception.tag} {misconception.description}")`）再随 `_apply_grade` 短写事务写入 `upsert_memory_entry(..., embedding=vec)`。
- **`backend/app/storage/branch_repo.py`**：分支结案时在进入写事务前批量 `embed_many` 结案摘要与暴露误解，再随短写事务一并落库。
- **`backend/app/storage/memory_repo.py`（`save_summary`）**：在进入 `async with self.db.write()` 前预计算 `effective_analogies` / `key_breakthroughs` / `resolved_misconceptions` 向量，再同事务写入。
- **`backend/app/memory/service.py`（`build_turn_context`）**：在主线读取上下文时，先用 `kp.name + latest_user + kp.summary` 在事务外调用 `embedder.embed(...)`，再传给 `retrieve_episodic_memories(..., query_embedding=q_vec)`。

### 2.6 单元测试扩充（`backend/tests/test_episodic_memory_fts5.py`）
在保留原有 30 项测试全部通过的基础上，新增覆盖：
1. **跨学科零字面重合语义召回**：使用确定性 Fake Embedder，存储数学类比 `"把等式看作天平保持两端平衡"`，用零共同汉字的查询 `"化学方程式配平质量守恒"` 成功召回（`cross_course=True`），且低相似度无关向量（`< 0.45`）被准确过滤；
2. **向量编解码与维度隔离**：`pack_vector` / `unpack_vector` 精度还原，不同维度历史向量不引发异常且不误参与点积；
3. **Embedding 失败优雅降级 + 隐私先过滤**：`embed()` 抛异常时自动无感切至 FTS5 兜底；含 `_PRIVATE` 的文本绝不调用底层 `embed()`；
4. **连续中文长句 FTS5 回归（兜底修复验证）**：
   - `"传输层建立可靠连接与三次握手原理"` 与 `"请问为什么这里需要三次握手而不是两次"` 在 `embedding=None` 时也能精准召回 `"把三次握手类比成打电话确认双方听筒和话筒都正常"`；
   - 无关句子 `"请问为什么会这样"` 不会误召回 `"为什么光合作用需要光照"`。

---

## 3. 交付前必跑校验清单

请在 `backend/` 目录下运行并确保全绿：
1. `uv sync`（确保 `fastembed` 正确安装且锁文件同步）
2. `uv run ruff check .`
3. `uv run pytest`（全量测试通过且离线零外网模型下载）

交付完成后**不要提交 Git**，汇报改动文件、新增测试与校验结果即可，随后由指挥官开展 Code Review 及真实 `BAAI/bge-small-zh-v1.5` + `deepseek-flash` 跨学科语义召回实测。
