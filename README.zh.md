<p align="right">
  <strong>简体中文</strong> | <a href="README.md">English</a>
</p>

# Supergravity

<p align="center">
  <img src="assets/logo.svg" alt="Supergravity logo" width="96" height="96" />
</p>

> **by ZeroZoneX · 通过一个统一 MCP 服务、共享 Skills 与额度安全护栏，把你已付费的网页端 AI 订阅权益直接接入编码 Agent。**  
> 作者：**B站IM榴莲 (IMLIULIAN)** · Apache-2.0 License

Supergravity 将仅限网页端使用的订阅权益（v0.1 首发覆盖 **Google AI Ultra 全家桶**）封装为干净、可编排的工具与技能，一套仓库同时适配 **Antigravity**、**Claude Code**、**Gemini CLI** 与 **OpenAI Codex**。

---

## 内置 Provider（v0.1 — Google AI Ultra 套件）

| Provider | 网页端入口 | Agent 可调用的能力 | 内置安全护栏 |
| :--- | :--- | :--- | :--- |
| **Colab Pro+** | `colab.research.google.com` + `colab-mcp` | 无头执行云端 Python / GPU / TPU（兼容 Chrome 142+ `local-network-access` 权限）、查看活跃运行时、一键终止全部会话 | 临时会话默认退出即销毁 + 强制 `colab_disconnect_all` 护栏与可选 `Stop` Hook |
| **Google Flow & Flow Music** | `flow.google.com`, `www.flowmusic.app` | 视频、图像与音乐生成、素材下载、实时 UI 控件探查 | 默认 `submit=False` 仅准备不扣点 + 独占 PID 文件锁防并发重提 |
| **Google Whisk & Animate** | `labs.google/fx/tools/whisk` | Subject / Scene / Style 多图参考混创 + 8 秒图生视频 | 默认 `submit=False` 试跑 + 外置选择器热覆写 |
| **NotebookLM Ultra** | `notebook.google.com` + `nlm` CLI | 严格引文溯源问答、多源资料导入、Fast/Deep Research、Studio 产物（播客/视频/幻灯片/报告） | 拦截无人值守交互登录；复用加密钥匙串登录态 |
| **Gemini Web Deep Research** | `gemini.google.com` | 自动触发网页端 Deep Research（支持 `--query-file` 与 `--resume-url` 断点续接），导出干净的本地 Markdown 报告 | 默认 `submit=False` + 研究计划确认开关 + 过滤思考过程面板 |

---

## 快速上手（3 条命令）

前置环境：Python 3.11+（推荐由 [`uv`](https://docs.astral.sh/uv/) 自动管理）、Google Chrome / Chromium。

```bash
# 1. 在独立工具环境中安装 Supergravity CLI 与统一 MCP 服务
# 从 PyPI 安装（推荐；国内可加清华源 -i https://pypi.tuna.tsinghua.edu.cn/simple）：
uv tool install supergravity-mcp
# 或直接从 GitHub 安装：
# uv tool install git+https://github.com/IMLIULIAN/supergravity.git
# 若命令行暂未找到 `supergravity`，运行 `uv tool update-shell` 后重开终端。

# （可选）一并安装 Colab Pro+ 与 NotebookLM 上游辅助工具：
supergravity install --install-extras

# 2. 自动检测并注册至 Antigravity / Claude Code / Gemini CLI / Codex
supergravity install

# 3. 在隔离 Chrome 配置中人工登录一次，随后执行健康体检
supergravity login
supergravity doctor
```

> **通用 MCP 客户端直连（`uvx`）**：其他支持标准 stdio MCP 的客户端（Cursor、Windsurf、Claude Desktop、Cline 等）也可直接配置 `"command": "uvx", "args": ["supergravity-mcp"]`。

> **跨平台零硬编码（Windows / macOS / Linux）**：配置、登录 Profile、日志、锁文件与导出产物默认全部集中在 `~/.supergravity/`，不污染业务项目目录。支持 `--profile work` 或 `SUPERGRAVITY_PROFILE_DIR` 随时切换或复用已有登录态。

---

## 四大 Agent 原生安装

单一仓库内置四大主流 Agent 生态的原生清单，共享同一套 `skills/` 目录与同一个 `supergravity-mcp` stdio 服务：

- **Antigravity**：执行 `supergravity install --target antigravity`（安装至 `~/.gemini/config/plugins/supergravity/`，含 `plugin.json`、`mcp_config.json`、`rules/AGENTS.md`、`hooks.json` 与 6 个 `skills/`），可在 Customizations / Plugins Manager 中随时开关。
- **Claude Code**：
  - 使用安装器：`supergravity install --target claude`
  - 或通过 GitHub 原生市场安装：
    ```text
    /plugin marketplace add IMLIULIAN/supergravity
    /plugin install supergravity@supergravity
    ```
- **Gemini CLI**：
  - 使用安装器：`supergravity install --target gemini`
  - 或通过原生扩展安装：
    ```bash
    gemini extensions install https://github.com/IMLIULIAN/supergravity
    ```
- **OpenAI Codex**：
  - 执行 `supergravity install --target codex` — 自动将 `skills/`（含 `agents/openai.yaml`）同步至 `~/.agents/skills/`，并先备份再幂等写入 `[mcp_servers.supergravity]` 到 `~/.codex/config.toml`。

---

## 常用 CLI 与 MCP 工具

### CLI 速查

```bash
supergravity status                                       # 查看配置与 Chrome CDP 就绪态
supergravity doctor [--live]                              # 全量体检（Chrome、上游工具、登录态、四端注册）
supergravity login                                        # 启动可见隔离窗口完成一次性登录并同步 NotebookLM Cookie
supergravity colab run --code "print(1+1)"                # 云端运行 Python（默认退出自动释放临时运行时）
supergravity colab disconnect-all                         # 强制销毁全部活跃 Colab 运行时并核验清零
supergravity flow inspect --target flow                   # 导出实时 Flow 按钮、输入框与额度状态
supergravity flow video --prompt "..."                    # 试跑准备（加 --submit 才实际消耗额度生成）
supergravity whisk image --prompt "..."                   # 试跑准备（加 --submit 才实际生成）
supergravity research run --query-file ./q.txt --submit   # 跑通 Gemini Deep Research 并导出 Markdown（支持 --resume-url）
supergravity notebooklm check                             # 非交互检查 NotebookLM 登录态
```

### 统一 MCP 工具（`supergravity-mcp`，共 21 个）

- **基础诊断**：`supergravity_status`、`supergravity_inspect_ui`
- **Flow & Flow Music**：`flow_generate_video`、`flow_generate_image`、`flowmusic_generate`、`flow_download_latest`
- **Whisk**：`whisk_generate_image`、`whisk_animate`
- **Gemini Deep Research**：`gemini_deep_research`
- **Colab Pro+**：`colab_run_code`、`colab_list_sessions`、`colab_disconnect_all`
- **NotebookLM**：`notebooklm_status`、`notebooklm_list`、`notebooklm_create`、`notebooklm_add_source`、`notebooklm_query`、`notebooklm_research_start`、`notebooklm_studio_status`、`notebooklm_download`、`notebooklm_run_cli`

---

## 网页改版零代码热修复

所有 DOM 选择器统一外置在 [`src/supergravity/core/selectors.yaml`](src/supergravity/core/selectors.yaml)。若上游网页按钮文案或结构变化：

1. 运行 `supergravity <flow|whisk|research> inspect` 查看当前可见按钮与输入框。
2. 仅将变化的键写入 `~/.supergravity/selectors.yaml`，Supergravity 会自动深度合并覆写，无需改动源码。

---

## 扩展更多网页订阅服务

继承 `src/supergravity/core/provider_base.py` 中的 `BaseWebProvider`，即可直接复用隔离 Chrome CDP 会话、登录/人机验证熔断器、PID 独占锁、UI 控件探测与 `blob:`/HTTP 媒体下载能力，再补充对应的 `skills/<provider>/SKILL.md` 即可接入。

---

## 隐私、安全与合规声明

1. **纯本地会话隔离**：Cookie、Chrome Profile、日志与导出产物仅保存在本机 `~/.supergravity/`，不向任何第三方服务器传输凭据。
2. **严禁绕过登录与人机验证**：遇到登录跳转、首次条款确认或 CAPTCHA / 人机校验时，所有工具立即熔断返回 `auth_required` / `onboarding_required` / `captcha_blocked`，交由用户通过 `supergravity login` 亲自完成。
3. **服务条款提示**：`colab-mcp` 为 Google 官方开源 MCP 服务；Flow、Whisk、NotebookLM 与 Gemini 网页自动化属于非官方适配，请仅用于本人已授权的订阅账号并遵守对应平台服务条款。

## 文档与社区

- [更新日志 (CHANGELOG)](CHANGELOG.md)
- [贡献指南 (CONTRIBUTING)](CONTRIBUTING.md)
- [安全策略 (SECURITY)](SECURITY.md)
- [第三方声明 (NOTICE)](NOTICE)

## 开源协议

[Apache-2.0](LICENSE)
