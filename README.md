# PeerLink

[English](README.en.md) · [MIT](LICENSE) · Windows x64 · Python 3.11+

**在一个窗口里，让 Codex 和 Google Antigravity 对着同一份资料讨论。** 你决定谁先说、讨论几轮，也可以中途插话。PeerLink 调用本机已登录的两个官方 CLI，另附可选的双向 MCP 服务。

![PeerLink 空白群聊窗口，含添加文件、项目文件夹、轮次和模型设置](docs/preview.png)

## 试一次讨论

点击「新建群聊」，选择「两位都答」和 3 轮，输入一个有明确目标的问题。

> 请评审这个小项目的发布计划。第一轮各自找出风险，第二轮检查对方的判断，第三轮列出上线前必须完成的三件事。引用文件时请写明文件名。

每轮每位回答一次。3 轮最多会发起 6 次请求，双方各 3 次。群里每位成员有独立的 CLI 会话。轮到某位发言时，PeerLink 会补送该成员上次发言以后新增的可见消息。

| 你想做的事 | 操作 |
| --- | --- |
| 限制发言人 | 消息开头输入 `@Codex` 或 `@Antigravity`，本次只发起一次请求。群内上下文仍然共享。 |
| 补充条件 | 直接按 Enter 插话。已发出的请求会先完成，下一位起可见。最后一条生成时的留言在下次提问时送达。 |
| 先停下来核对 | 「暂停」会阻止下一次调用。「结束讨论」取消未发出的请求。任一方报错会停止后续轮次。 |
| 选择模型 | 右上角「模型与思考」可分别选择模型和可用档位，下一次提问或讨论生效。 |
| 只给一方看 | 使用「单独提问」，关闭「双模型复核」。开启复核会将问题和第一份回复发给另一方。 |

## 从源码运行

准备 Windows x64、Python 3.11 或更高版本、.NET Framework 4.x 的 64 位 C# 编译器和 Microsoft Edge WebView2 Runtime。先安装并登录 Codex CLI 和 Antigravity CLI。项目使用 ChatGPT 和 Google OAuth 账号登录模式，实际请求会使用对应账号的额度。

在 PowerShell 中运行以下命令。建议把项目放在只有自己可以访问的本地目录。

```powershell
git clone https://github.com/landscapelee/PeerLink.git
Set-Location PeerLink
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\build.cmd
.\.venv\Scripts\python.exe -I -B peerlink.py doctor
.\PeerLink.exe
```

构建脚本从 NuGet 获取 `Microsoft.Web.WebView2`，校验固定版本和 SHA-256 后提取必需的 DLL、许可证及声明。已有同版本的本地包时可用 `.\build.cmd --sdk 路径.nupkg`。运行时请保留 EXE 旁的 Python、HTML 和 WebView2 文件。

桌面程序优先使用 `PEERLINK_PYTHON` 指定的解释器，随后查找项目的 `.venv` 和系统 PATH。若 `doctor` 找不到官方 CLI，可在启动前设置以下环境变量，值为可信的原生可执行文件绝对路径。

| 环境变量 | Windows 默认查找位置 |
| --- | --- |
| `PEERLINK_CODEX_EXE` | `%LOCALAPPDATA%\Programs\OpenAI\Codex\bin\codex.exe` |
| `PEERLINK_AGY_EXE` | `%LOCALAPPDATA%\agy\bin\agy.exe` |

客户端的命令行选项和登录提示可能变化。若检查失败，先核对两端的版本、登录方式和可执行文件路径。只有网页账号、没有安装对应 CLI 时，无法发起群聊请求。

## 共享资料

点「添加文件」或「项目文件夹」，勾选文件，检查右侧文字，点「确认引用」并发送。两位按发言顺序收到同一份预览文字。需要更新时点「重新读取」并重新确认。讨论中可以暂停后追加资料。

- 支持有文字层的 PDF、DOCX、XLSX、PPTX、CSV、Markdown、LaTeX 和常见源码。图片、扫描件没有 OCR，版式和公式可能不完整。
- 每条引用最多 60 个文件、60,000 字符。较长内容会节选。可以按文件名筛选、按关键词定位，或分批分享。
- 默认跳过隐藏目录、常见依赖目录、链接和疑似敏感文件。过滤可能漏掉私密信息。发送前请核对预览中的文件名、相对路径和文字。
- 单条群聊消息最多 5,000 字符。补送的对话上下文上限为 12,000 字符，资料另计。过长的历史会节选。

## 可选的 MCP 接入

桌面群聊可以独立运行。如果希望从两个原应用里互相提问，可在项目根目录打印两份配置。

```powershell
.\.venv\Scripts\python.exe -I -B peerlink.py --data .\data config --enable-ask
```

将输出中的 TOML 部分合并到 Codex 的 MCP 配置，将 JSON 中的 `peerlink` 条目合并到 Antigravity 的 `mcpServers`。保留其他服务。两端应使用同一个数据目录，且 `serve` 后面的身份分别是 `codex` 和 `agy`。刷新对应客户端的 MCP 服务即可使用。

- `peer_send` 和 `peer_read` 读写本地信箱，不会唤醒对端。
- `peer_ask` 仅在显式启用 `--enable-ask` 后提供。调用会把可见消息发给另一端，可能消耗订阅额度。建议保留逐次确认。
- 运行 `config` 仅打印配置。无需直接修改另一方的账号文件，也无需向 PeerLink 粘贴访问令牌。

## 数据边界

桌面窗口通过标准输入输出与本机 Python 进程通信。发送问题、引用资料或使用复核时，对应服务商会收到相关内容。软件不会自动导入其他桌面窗口的聊天，也不会显示模型内部推理。

`data/` 中的 SQLite 数据库以明文记录对话、已发资料、续聊标识和偏好。群聊和单聊默认保留 7 天，信箱 24 小时，在后续运行时清理。本地移除记录不会删除官方客户端的历史。请勿公开自己的运行目录、配置、数据库、浏览器缓存或包含原始消息的日志。

## 测试与贡献

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover
```

离线测试使用模拟回复和临时数据库。提交问题时，请附 Windows、Python 及两个 CLI 的版本和脱敏后的复现步骤。请勿附上账号令牌、个人文档或原始聊天记录。

PeerLink 是独立社区项目，与 OpenAI、Google 或 Microsoft 没有官方隶属关系。项目源码采用 [MIT 许可证](LICENSE)。外部工具和依赖适用各自的许可证及使用条款。
