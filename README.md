# AI 个性化教学平台

上传一份讲义，写下希望学会的技能，教学 Agent 会根据教材拆解知识点，按先修关系生成学习路径。学习过程中，你可以选中一句没看懂的话单独追问，再回到原来的讲解位置继续练习。

这是一个用于本地演示的全栈 Web 应用。前端采用 Next.js、React 和 TypeScript，后端采用 FastAPI 和 SQLite，通过 SSE 流式返回教学内容。

## 体验一节课

1. 在首页选择示例教材 [一元一次方程与数量关系](backend/data/samples/linear_equation_intro.md)，也可以粘贴讲义，或上传 Markdown、TXT、PDF 文件。
2. 填写学习目标，例如「我想根据两种套餐的收费规则列方程，算出什么时候两者同价」，点击「生成学习路径」。
3. 进入知识点学习。遇到不明白的推导，选中文字发起旁问。也可以用 [从一条直线到神经网络](backend/data/samples/neural_network_intro.md) 体验另一类课程。
4. 尝试独立完成随堂练习。系统会区分已讲解、借助提示答对和独立作答，重复提交同一道题不会重复计分。

示例文件只提供教材原文和建议目标。学习路径、讲解与练习在运行时生成，分步图解和交互实验会随教学内容变化。

## 本地运行

准备 Python 3.12、uv、Node.js 22 和 pnpm。以下命令使用 PowerShell。

```powershell
git clone https://github.com/keichi333/AI_education_platform.git
cd AI_education_platform
```

### 1. 配置后端

在项目根目录执行以下命令。已有配置时保留原文件。

```powershell
cd backend
uv sync --locked
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

编辑 `backend/.env`，将 `LLM_API_KEY` 填为自己的模型服务密钥。默认使用 DeepSeek，模型名为 `deepseek-flash`。其他选项见 [后端配置模板](backend/.env.example)。

**隐私提示**　生成课程时，后端会向配置的模型服务发送教材片段和相关学习内容，可能产生调用费用。请使用获准分享的材料。密钥只放在后端本地配置中，切勿提交到 Git 或写入前端环境变量。

在同一个终端启动后端。

```powershell
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 [健康检查](http://127.0.0.1:8000/api/v1/health)。`status` 为 `ok` 表示服务已启动，`llm_configured` 为 `true` 表示已读取密钥。首次生成学习路径时才能验证模型调用是否成功。

### 2. 启动前端

在项目根目录打开第二个终端。

```powershell
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

打开 [教学工作台](http://127.0.0.1:3000)。前端默认连接本机 8000 端口。如需更改，参照 [前端配置模板](frontend/.env.example) 在 `frontend/.env.local` 设置 `NEXT_PUBLIC_API_BASE_URL`，然后重启前端。调整前端端口时，也要同步修改后端的 `CORS_ORIGINS`。

## 开发与验证

后端首次启动时自动执行数据库迁移，默认数据库位于 `backend/data/runtime/tutor.db`。本地演示请保持服务仅监听回环地址。

在 `backend/` 下运行代码检查与测试。

```powershell
uv run ruff check .
uv run pytest
```

在 `frontend/` 下运行类型检查、测试与生产构建。

```powershell
pnpm tsc --noEmit
pnpm vitest run
pnpm build
```

有关教学决策、评测和数据存储，请参阅 [系统架构](docs/architecture.md)。界面约定与开发进度分别见 [前端设计规范](docs/frontend-design-spec.md) 和 [项目进度](PROGRESS.md)。
