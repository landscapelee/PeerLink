# PeerLink

[简体中文](README.md) · [MIT](LICENSE) · 1.7.0 · Windows x64 · Python 3.11+

Bring Codex and Google Antigravity into a three-person conversation on Windows. Share a document, pick a speaker order and let the two clients respond to each other for a fixed number of rounds. You can pause, interject or end the discussion. The current desktop interface is in Simplified Chinese.

![Simulated independent reviews of the same checklist in PeerLink](docs/preview.png)

## Build and run

Install Python 3.11+, the 64-bit .NET Framework 4.x C# compiler, Microsoft Edge WebView2 Runtime and both vendor CLIs. Sign in to Codex with ChatGPT and to Antigravity with Google OAuth. Requests count against the respective accounts. Use a local directory that other users cannot access. For slide previews install LibreOffice for Windows in the default location with its bundled Python interpreter.

```powershell
git clone https://github.com/landscapelee/PeerLink.git
Set-Location PeerLink
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\build.cmd
.\.venv\Scripts\python.exe -I -B peerlink.py doctor
.\PeerLink.exe
```

The build downloads a pinned Microsoft.Web.WebView2 package from NuGet and checks its SHA-256 digest before extraction. To use an existing copy instead, pass `--sdk path-to-package.nupkg` to `build.cmd`. Keep the Python modules, HTML, DLLs and third-party notices alongside the executable.

PeerLink uses `PEERLINK_PYTHON`, then the local virtual environment, then Python on PATH. If the CLI installation directories differ from the defaults, set `PEERLINK_CODEX_EXE` and `PEERLINK_AGY_EXE` to absolute paths to the trusted native executables. Run the login check again before sending a message. CLI flags and authentication messages can vary between releases.

## First conversation

1. Select **新建群聊** (new group). Use **模型与思考** to choose a model and supported reasoning level per client.
2. Drag files or folders into the window, use **添加文件** to pick files or **只读路径** to confirm a local path. Review the selected text and images, then click **确认引用**. Sharing starts when you send the message.
3. Choose **两位都答** and 1–10 rounds. One round allows one response from each client. By default, both clients work independently in the first round and see each other’s answers from round two. Other modes include adversarial review, decision making and sequential discussion. Use **暂停** to pause, **继续** to resume and **结束讨论** to cancel pending turns.
4. Type while the discussion is running to interject. The message takes effect on the next request. If the last response is already in progress, your note will be included the next time the conversation resumes.

An @mention limits who answers a new question but keeps the room history shared. For a separate conversation, use **单独提问** with **双模型复核** disabled. Enabling review sends the question and first answer to the second service.

## Read-only previews

Select visible PPTX or PPT slides by page. Each selected slide includes a static image and available text. Fonts and layout can differ. Speaker notes, hidden slides and playback are excluded. If rendering fails, PPTX can fall back to text. Each scan supports up to 120 slides, subject to memory and time limits. Use **下一批** to select the next batch of images and check any text files that remain selected.

Image files produce visual previews. Video files produce a set of sampled frames without audio. DOCX, XLSX, text-based PDF, CSV, Markdown, LaTeX and source files provide text. To discuss a scanned page or embedded figure, share it separately as an image.

![Selecting slides in a sample presentation](docs/slides.png)

## Optional desktop sync

Open **客户端同步** in an existing group. Enable Codex, ask it a question in the group and use **打开 Codex** to open the thread. For Antigravity App, [configure the hooks](docs/hooks.md) first, select **去配对**, then send the pairing code and your question in a new conversation. Sync is off by default. Disconnect with **断开**.

Linked prompts and final answers can reach the other group member. Recent group text can accompany future client prompts. Client attachments, tool logs and internal reasoning are excluded from the return path. Retrying a failed independent first turn for a linked Codex thread uses a fresh CLI session and may resend earlier material from that group, including material shared before pairing.

## Privacy and storage

Check file names, relative paths, text and images before sending. Filters can miss private content. Each message can include up to 60 items, 60,000 characters and 12 preview images. Large documents may be excerpted. Share only material you can send to the selected providers.

The desktop app communicates with a Python process over standard input and output. Conversation history, shared excerpts, continuation identifiers and preferences are stored in plaintext in `data/`. Local chat records are normally retained for seven days and mailbox entries for 24 hours. Cleanup runs during subsequent use. Deleting a local conversation does not delete provider records.

## Optional MCP bridge

Run the following command in the repository root to print both client configurations.

```powershell
.\.venv\Scripts\python.exe -I -B peerlink.py --data .\data config --enable-ask
```

Merge the TOML entry into Codex and the JSON server entry into Antigravity. Both need the same data directory with different `serve` roles. Refresh the clients' MCP connections. Omit `--enable-ask` for mailbox-only use. The mailbox tools are `peer_send` and `peer_read`. The optional `peer_ask` tool sends a prompt to the other service and may consume subscription quota. Keep explicit approvals enabled.

## Tests

Install LibreOffice and Node.js for the full suite.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -B -m unittest discover
```

The offline suite uses temporary databases and mocked responses. Please redact personal data from bug reports. Include the operating system, Python and CLI versions and concise reproduction steps.

An independent community project. OpenAI, Google and Microsoft do not sponsor or maintain PeerLink. Project code is available under the [MIT License](LICENSE). Dependencies and external services have their own licenses and terms.
