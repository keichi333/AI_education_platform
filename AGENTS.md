# AGENTS.md — AI 个性化教学 Agent 项目总规约

本项目为「基于 AI Agent 的个性化教学系统」（演示级全栈 Web 应用），采用 **指挥官（Antigravity）× 执行官（Codex）** 协同开发模式。所有参与开发的 Agent 必须严格遵守以下规则。

---

## 1. 角色边界与协作纪律

- **Antigravity（指挥官 & 审核官）**：负责架构设计、数据与接口契约维护（`docs/architecture.md`）、视觉规范（`docs/frontend-design-spec.md`）、原子工单签发（`docs/tasks/`）、进度与交接看板更新（`PROGRESS.md`）、代码 Review、验收验证与 Git 提交。**不直接编写业务源码。**
- **Codex（执行官）**：严格按指派工单（`docs/tasks/Mx-yy-*.md`）编写业务代码与自动化测试，交付前必须运行工单要求的全部校验命令并确保全绿。
  - **禁止越界**：未经工单许可，不得改动冻结的数据表 Schema、API/SSE 字段契约、或引入未批准的重型框架（如 LangChain、LangGraph、CopilotKit、Redis、PocketBase 等）。
  - **遇到歧义立即停手反馈**，不要自行猜测改写架构。

---

## 2. 不可妥协的核心产品红线

1. **严禁硬编码/预制教学内容**：
   - 知识点路径（Mastery Path）、教学讲解、随堂练习题、以及后续 Phase 2 的交互式图解与小实验，**必须由 Agent 根据用户实际输入的教材/讲义动态拆解与生成**。
   - 测试样例教材可放在 `backend/data/samples/` 供演示导入，但代码逻辑中绝不允许针对样例教材写死分支、写死路径或写死交互实验组件。
2. **严禁覆盖等于掌握**：
   - AI 讲解完成仅推进为 `covered`，受助/提示后答对仅推进为 `practiced_assisted`；只有独立完成验证才可推进量化掌握度或质性通关。
3. **严禁无护栏自由发挥**：
   - 每轮教学动作必须经过 `Layer 1 确定性教学护栏` 计算合法动作集，再由 `Layer 2 规划器` 在合法范围内决策，严禁跳过护栏直接放飞 LLM。
4. **题目答案严禁回传 LLM 记忆**：
   - 随堂测验的题干、标准答案与解析必须持久化在服务端 SQLite 中，由服务端统一校验与评分。

---

## 3. 技术栈与 DeepSeek 适配约定

- **后端**：Python 3.12 (`uv`) + FastAPI + Uvicorn + Pydantic v2 + SQLite (`aiosqlite`) + `openai` 官方异步 SDK + `pymupdf4llm`。
- **前端**：Next.js (App Router) + React 19 + TypeScript (strict) + Tailwind CSS v4 + `katex` + `react-markdown` + `dompurify` + `lucide-react`（Phase 2 引入 `@jetbrains/websandbox`）。
- **LLM 接口规范（主用 DeepSeek API / `deepseek-flash` 或兼容模型）**：
  - 统一通过环境变量配置：`LLM_API_KEY`、`LLM_BASE_URL`（默认 `https://api.deepseek.com`）、`LLM_MODEL`（默认 `deepseek-chat`，可按需切 `deepseek-flash` 等）、可选 `LLM_PLANNER_MODEL`。
  - **严禁将真实 API Key 写入仓库、测试文件或日志**；仅提交 `.env.example`。
  - **兼容容错**：DeepSeek 等轻量快速模型在结构化输出时可能偶尔包裹 Markdown 代码块（````json ... ````）或产生轻微格式偏差。所有结构化 LLM 调用必须经过统一的 `parse_structured_json()` 抽取清洗 + Pydantic 校验 + 最多 1 次自动纠错重试，禁止裸 `json.loads()` 直接崩溃。
  - **纯文本优先**：默认教材解析走文本/Markdown/LaTeX 抽取，不强制依赖视觉多模态 VLM 才能运行主流程。

---

## 4. 前端视觉与交互铁律

详细设计规范见 [docs/frontend-design-spec.md](docs/frontend-design-spec.md)，核心底线如下：
- **审美定位**：克制、通透、高级感的现代学术研究工作台（Editorial Academic Studio）—— 拒绝廉价渐变紫、拒绝粗糙卡片堆砌、拒绝花哨装饰。
- **靠布局表达层次**：避免多余的辅助标签、无意义徽章和冗长说明文字。
- **结构前瞻性**：Phase 1 的主布局必须原生预留右侧边栏/抽屉空间与文本划选锚点容器结构，确保 Phase 2 接入「旁问分支」与「交互实验沙盒」时无需推翻重写布局。

---

## 5. 本地参考项目库（只读）

`references/` 目录存放三个开源参考项目（已被 `.gitignore` 忽略，**严禁修改其中任何文件或将其提交至主仓库**）：
- `references/DeepTutor`（Apache-2.0）：参考领域模型、DAG 校验、掌握度计算、混合判题与提示词。
- `references/OpenIntelligentUI`（MIT）：Phase 2 参考安全沙盒渲染器、设计系统 Token 与 SVG 绘图规范。
- `references/vibe-learning`（MIT）：Phase 2 参考单 SVG 分步图解、DOM/SVG 划选锚定、旁问分支与费曼双图对照。

---

## 6. 校验命令（Codex 每次交付前必跑）

- 后端测试与代码检查（在 `backend/` 下）：
  - `uv run pytest`
  - `uv run ruff check .`
- 前端类型检查与测试（在 `frontend/` 下）：
  - `pnpm tsc --noEmit`
  - `pnpm vitest run`
  - `pnpm build`
