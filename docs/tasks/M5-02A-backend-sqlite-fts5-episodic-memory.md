# 工单 M5-02A：模块 02 学习记忆升级 — SQLite FTS5 情景记忆与跨轮/跨课精准召回

- **所属阶段**：Phase 5（第 2 个模块 · 02 学习记忆，纯后端工单，零前端改动）
- **负责方**：后端 Codex（执行官）
- **前置依赖**：`M5-01A` 已验收提交（`25b2af4`）；详细设计见 [docs/architecture-v5.md](file:///d:/Astudy/研究生/横向_AI教育_教学Agent/docs/architecture-v5.md) 第 3 节
- **核心目标**：基于 SQLite 3.49 原生 `FTS5`（`tokenize='trigram'`）构建零外部依赖的跨轮/跨课情景记忆索引，在教学轮次中自动召回与当前知识点最相关的 Top-3 历史有效类比、旁问结论与顽固复发误解并注入教学上下文。

---

## 1. 严守红线（交付否决项）

1. **零外部重依赖**：严禁引入向量数据库、Chroma、jieba 或重型检索框架，仅使用 SQLite 原生 `FTS5` 与纯 Python。
2. **隐私与答案防泄露**：所有写入与召回文本必须经过 `_PRIVATE` 敏感模式校验（复用 `memory_compressor.py` 规则），严禁索引任何题干答案、评分量规、API Key 或凭证；调用 `ProfileRepository.reset_profile()` 时必须同步清空 `memory_entries` 与 `memory_entries_fts`。
3. **查询注入与语法安全**：用户任意输入（如 `C++`、`a*b`、`"quoted"`、`OR NOT`、纯符号、空串）进入 FTS5 查询时绝不可抛出 `sqlite3.OperationalError`；所有查询词须做安全抽取与字面量转义，且召回失败时安全降级为空列表，绝不阻塞主线教学。
4. **短事务与零虚假掌握**：所有记忆写入复用既有短写事务（绝不在事务内等待 LLM）；历史召回仅用于辅助类比和规避误区，绝不改动 `mastery_score`、`learning_stage` 或跳过评测。
5. **纯后端范围**：不修改 `frontend/` 下任何文件，不改变既有公开 REST/SSE DTO 契约。

---

## 2. 具体实现范围与文件清单

### 2.1 数据库迁移 `007_memory_fts5.sql` 与 `backend/app/storage/migrations.py`
- 新增 `backend/app/storage/007_memory_fts5.sql` 并在 `migrations.py` 的 `_MIGRATIONS` 末尾注册（升级至 `version = 7`）：
  ```sql
  CREATE TABLE IF NOT EXISTS memory_entries (
      id TEXT PRIMARY KEY,
      session_id TEXT NOT NULL,
      path_id TEXT NOT NULL,
      course_id TEXT NOT NULL,
      kp_id TEXT NOT NULL,
      kp_name TEXT NOT NULL,
      entry_type TEXT NOT NULL,          -- 'misconception' | 'analogy' | 'branch_takeaway' | 'breakthrough'
      tag TEXT NOT NULL DEFAULT '',
      content TEXT NOT NULL,
      reoccurred_count INTEGER NOT NULL DEFAULT 1,
      resolved INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL,
      updated_at TEXT NOT NULL
  );
  CREATE INDEX IF NOT EXISTS idx_memory_entries_type_tag
      ON memory_entries(entry_type, tag, updated_at DESC);
  CREATE INDEX IF NOT EXISTS idx_memory_entries_session
      ON memory_entries(session_id, kp_id);
  CREATE VIRTUAL TABLE IF NOT EXISTS memory_entries_fts USING fts5(
      entry_id UNINDEXED,
      kp_name,
      tag,
      content,
      tokenize='trigram'
  );
  ```
- 确保从旧版数据库（`version <= 6`）经 `run_migrations` 无损升级至 `version = 7`。

### 2.2 情景记忆仓储函数（`backend/app/storage/memory_repo.py`）
- 新增轻量工具函数与方法（所有写操作接受 `conn` 以便复用调用方短事务）：
  1. `upsert_memory_entry(conn, *, session_id, path_id, course_id, kp_id, kp_name, entry_type, content, tag="", resolved=False, now=None) -> str | None`：
     - 对 `content` / `tag` 做空白规范化、截断（`<= 240` 字）及 `_PRIVATE` 过滤（命中受限词直接跳过返回 `None`）；
     - 去重与复发计数策略：
       - `entry_type == "misconception"` 且 `tag` 非空：若存在同 `entry_type` 与规范化 `tag` 的记录，则更新 `content`、`kp_name`、`resolved`、`updated_at`，且当新写入为未解决（`not resolved`）时 `reoccurred_count = reoccurred_count + 1`；同时同步删除旧 FTS 行并插入新 FTS 行；
       - 其它类型（`analogy` / `branch_takeaway` / `breakthrough`）：若存在同 `(entry_type, content)` 记录则仅更新 `updated_at` 不重复插入；否则插入 `memory_entries` 并写入 `memory_entries_fts`。
  2. `clear_episodic_memories(conn) -> None`：
     - 执行 `DELETE FROM memory_entries_fts; DELETE FROM memory_entries;`（供 `ProfileRepository.reset_profile()` 调用）。
  3. `retrieve_episodic_memories(conn, query_text: str, *, session_id: str, kp_id: str, limit: int = 3) -> list[dict]`：
     - 从 `query_text` 提取中英文词元（连续汉字片段与字母数字词）：
       - 长度 `>= 3` 的词元构造安全 FTS5 `OR` 匹配串（每个词元去双引号后用 `"..."` 包裹，限制最多 8 个词元防查询膨胀），使用 `memory_entries_fts MATCH ?` 联合 `memory_entries` 查询并结合 `bm25(memory_entries_fts)`、复发加权（`reoccurred_count`）与跨会话优先进行排序；
       - 若 FTS5 命中不足 `limit` 条（例如仅含 2 字中文短词如“握手”“方程”），使用参数化 `LIKE` 在 `memory_entries` 温和补充去重命中；
     - 过滤掉任何命中 `_PRIVATE` 的行，排除与当前正在学习的同 `(session_id, kp_id)` 完全重复的刚写入 `branch_takeaway` 冗余项（已有 `recent_branch_takeaways` 覆盖），优先保留**跨课程/跨知识点可迁移类比、历史结案结论与顽固复发误解**；
     - 返回最多 `limit` 条紧凑结构：
       ```python
       {
           "entry_type": row["entry_type"],
           "kp_name": row["kp_name"],
           "tag": row["tag"],
           "content": row["content"][:160],
           "reoccurred_count": row["reoccurred_count"],
           "resolved": bool(row["resolved"]),
           "cross_course": row["session_id"] != session_id,
       }
       ```

### 2.3 四个写入点接入
1. **`backend/app/engine/evaluator.py`**：
   - 在 `_apply_grade` 同一短写事务内，当 `misconception_item` 非空时调用 `upsert_memory_entry(..., entry_type="misconception", tag=misconception_item.tag, content=misconception_item.description, resolved=misconception_item.resolved, now=now)`。
2. **`backend/app/storage/branch_repo.py`**：
   - 在分支结案写事务内（调用 `_merge_misconceptions` 处），将 `takeaway.one_line_summary` 以 `entry_type="branch_takeaway"` 写入，并将 `takeaway.exposed_misconceptions` 逐条以 `entry_type="misconception"` 写入。
3. **`backend/app/storage/memory_repo.py`（`save_summary`）**：
   - 成功更新 `sessions.summary_memory_json`（`rowcount > 0`）后，在同一写事务内将 `summary.effective_analogies`（`analogy`）、`summary.key_breakthroughs`（`breakthrough`）与 `summary.resolved_misconceptions`（`misconception`, `resolved=True`）同步索引入 `memory_entries`。
4. **`backend/app/storage/profile_repo.py`（`reset_profile`）**：
   - 重置默认长期档案时同步调用 `clear_episodic_memories(conn)`。

### 2.4 上下文组装与 Prompt 引导
1. **`backend/app/storage/memory_repo.py`（`context_data`）与 `backend/app/memory/service.py`（`build_turn_context`）**：
   - 当 `thread_id == "main"` 时，以当前 `kp.name + kp.summary` 以及最近一条用户发言摘要构造查询，调用 `retrieve_episodic_memories(..., limit=3)`；
   - 仅当召回结果非空时，将其写入 `planner_summary["episodic_memories"]` 与 `executor_context["episodic_memories"]`。
2. **`backend/app/engine/prompts.py`**：
   - 在系统提示词中增加简短、克制的 1 句引导：当上下文包含 `episodic_memories` 时，可自然引用学生过往受用的类比或提前防范复发误解，禁止生硬复述内部字段或将其当作当前知识点已掌握的证据。

### 2.5 单元测试（`backend/tests/test_episodic_memory_fts5.py`）
覆盖以下全部场景：
1. **迁移升级**：从版本 6 升级至版本 7 无损创建 `memory_entries` 与 `memory_entries_fts`；
2. **中英文 FTS5 召回与特殊字符防注入**：中文 3 字以上（如“三次握手”“光合作用”）、2 字短词（如“方程”“握手”）、英文术语（如 `TCP`/`Session`）均可精准命中；含 `C++`、`"`、`*`、`OR NOT` 等恶意/特殊字符查询零报错；
3. **复发计数与跨课召回排序**：同一误解 `tag` 两次出现后 `reoccurred_count == 2`，跨新课程学习相似主题时成功召回并标记 `cross_course=True`；
4. **四大写入点联动**：评测误解写入、旁问结案回流写入、`save_summary` 类比/突破沉淀写入，以及 `reset_profile()` 一键清空 `memory_entries` 与 `memory_entries_fts`；
5. **隐私防泄露**：含 `expected_answer` / `标准答案` / `sk-1234567890` 的文本绝不被索引或召回；
6. **上下文注入**：`MemoryService.build_turn_context` 在主线有命中时透出 `episodic_memories`（最多 3 条），无命中或旁问线程不冗余注入。

---

## 3. 交付前必跑校验清单

请在 `backend/` 目录下运行并确保全绿：
1. `uv run ruff check .`
2. `uv run pytest`（现有 607 项 + 新增 FTS5 情景记忆测试全部通过）

交付完成后**不要提交 Git**，汇报改动文件、新增测试与校验结果即可。
