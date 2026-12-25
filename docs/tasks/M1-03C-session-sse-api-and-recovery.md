# 工单 M1-03C：会话/测验 REST & SSE 路由、断流恢复与闭环集成测试（V1.1）

- **所属阶段**：Phase 1（后端 API 合龙与全闭环验证）
- **前置依赖**：`M1-03B`
- **执行方**：Codex
- **必读文档**：根目录 `AGENTS.md`、`docs/architecture.md`（V1.1 第 4 & 5 节）

---

## 1. 任务目标

将 `M1-03A` 与 `M1-03B` 封装为完全符合 `docs/architecture.md` V1.1 契约的薄路由层（`sessions.py` & `quizzes.py`），打通完整 SSE 流式输出、页面刷新/断流恢复、幂等提交与提示接口，并用全链路集成测试覆盖 Phase 1 后端全部核心验收场景。

---

## 2. 具体交付清单

1. **会话与 SSE 路由 (`backend/app/api/sessions.py`)**：
   - `GET /api/v1/sessions/{session_id}/messages?thread_id=main`：
     - 返回 `SessionMessagesSnapshot`：`{ session, messages, active_quiz, kp_states, path_progress_pct, course_completed, all_remaining_deferred }`；
     - 严格过滤字段：所有返回体均使用公开 DTO，绝不泄露未完成测验的 `expected_answer` / `rubric` 或内部系统提示词。
   - `POST /api/v1/sessions/{session_id}/turn`：
     - 接收 `{ request_id, intent, content?, thread_id?, action_hint? }`；
     - 校验 `intent == "message"` 时 `content` 非空；
     - 返回 `StreamingResponse(..., media_type="text/event-stream")`（带 `Cache-Control: no-cache`, `X-Accel-Buffering: no`）；
     - 严格按 V1.1 第 5.2 节格式化输出 7 类标准 SSE 事件：`turn_started`, `planning`, `token`, `quiz_card`, `state_update`, `done`, `error`；
     - 监听客户端断开连接（`request.is_disconnected()` / `asyncio.CancelledError`），确保协调器及时中止并恢复会话状态。
2. **测验路由 (`backend/app/api/quizzes.py`)**：
   - `POST /api/v1/quizzes/{quiz_id}/hint` → 调用 `evaluator.provide_quiz_hint`，返回 `{ quiz_id, hint_text, assistance_used: true }`；
   - `POST /api/v1/quizzes/{quiz_id}/submit` → 接收 `{ request_id, answer }`，调用 `evaluator.evaluate_quiz_submission`，返回 `{ quiz, kp_state, path_progress_pct, course_completed, all_remaining_deferred }`（已判题重复提交幂等返回，并发冲突返回 `409`）。
3. **路由挂载与统一错误处理 (`backend/app/main.py`)**：
   - 注册 `courses`, `paths`, `sessions`, `quizzes` 全部路由，统一映射业务异常（`404`, `409`, `422`）为清晰的 `{ code, message }` JSON 响应。
4. **端到端后端闭环集成测试 (`backend/tests/test_closed_loop_api.py`)**：
   - 使用 `httpx.AsyncClient` + `FakeLLMClient` 完整跑通以下全部场景：
     1. 两份不同样例教材分别导入，生成不同 DAG 路径；
     2. `intent="start"` 开启首轮讲解（确认历史中无假用户消息，知识点从 `not_started` 变为 `covered` 而非 `mastered`）；
     3. 连讲 2 轮后第 3 轮护栏生效，禁讲并切入检验；
     4. `POP_QUIZ` SSE 事件与 `GET /messages` 刷新恢复快照均**不含 `expected_answer` 和 `rubric`**；
     5. 同一题重复调用 `/submit`（双击/重试）幂等返回且仅计分 1 次；
     6. 调用 `/hint` 后再提交正确答案，仅推进 `practiced_assisted`，不提升独立掌握度；
     7. 费曼复述等待态下发送普通追问被判 `ungraded` 不扣分；
     8. 连续独立答对（或概念类费曼通过 + 独立应用正确）后满足门槛，合法触发 `ADVANCE_NEXT` 推进到下一节点，直至最后一个节点达标进入 `course_completed=True`；
     9. 将剩余节点全部 `defer` 后，验证 `all_remaining_deferred=True` 且 `course_completed=False`；
     10. 模拟流式中途异常，验证下发 `error(recover_via_messages=true)` 且随后 `GET /messages` 可干净恢复、`sessions.interaction_state` 未卡死。

---

## 3. 禁止事项

- 禁止把业务规则写进 `api/*.py` 路由函数里，路由只做参数校验、调用服务/协调器与格式化响应。

---

## 4. 验收命令（交付前必跑且全绿）

```powershell
cd backend
uv run ruff check .
uv run pytest
```
