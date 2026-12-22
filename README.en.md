# PeerLink

[简体中文](README.md) · [MIT](LICENSE) · Windows x64 · Python 3.11+

Bring Codex and Google Antigravity into a three-person conversation on Windows. Share a document, pick a speaker order and let the two clients respond to each other for a fixed number of rounds. You can pause, interject or end the discussion. The current desktop interface is in Simplified Chinese.

![PeerLink group chat with file selection and round controls](docs/preview.png)

## Build and run

Install Python 3.11+, the 64-bit .NET Framework 4.x C# compiler, Microsoft Edge WebView2 Runtime and both vendor CLIs. Sign in to Codex with ChatGPT and to Antigravity with Google OAuth. Requests count against the respective accounts. Use a local directory that other users cannot access.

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
2. Add files with **添加文件** or scan a local folder with **项目文件夹**. Review the text and select **确认引用** to attach it to the next message.
3. Choose **两位都答** and 1–10 rounds. One round allows one response from each client. The next speaker receives the previous reply. Use **暂停** to pause, **继续** to resume and **结束讨论** to cancel pending turns.
4. Type while the discussion is running to interject. The message takes effect on the next request. If the last response is already in progress, your note will be included the next time the conversation resumes.

An @mention limits who answers a new question but keeps the room history shared. For a separate conversation, use **单独提问** with **双模型复核** disabled. Enabling review sends the question and first answer to the second service.

## Privacy and storage

Only share information that you have permission to send to the chosen providers. PeerLink extracts selected text locally, including file names and relative paths. Each attachment preview is capped at 60 files and 60,000 characters. Large files can be excerpted. PDF text layers, DOCX, XLSX, PPTX, CSV, Markdown, LaTeX and common source files are supported. Images and scans have no OCR support. Check the preview before sending. Secret detection can miss sensitive content.

The desktop app communicates with a Python process over standard input and output. Conversation history, shared excerpts, continuation identifiers and preferences are stored in plaintext in `data/`. Local chat records are normally retained for seven days and mailbox entries for 24 hours. Cleanup runs during subsequent use. Deleting a local conversation does not delete provider records.

## Optional MCP bridge

Run the following command in the repository root to print both client configurations.

```powershell
.\.venv\Scripts\python.exe -I -B peerlink.py --data .\data config --enable-ask
```

Merge the TOML entry into Codex and the JSON server entry into Antigravity. Both need the same data directory with different `serve` roles. Refresh the clients' MCP connections. Omit `--enable-ask` for mailbox-only use. The mailbox tools are `peer_send` and `peer_read`. The optional `peer_ask` tool sends a prompt to the other service and may consume subscription quota. Keep explicit approvals enabled.

## Tests

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover
```

The offline suite uses temporary databases and mocked responses. Please redact personal data from bug reports. Include the operating system, Python and CLI versions and concise reproduction steps.

An independent community project. OpenAI, Google and Microsoft do not sponsor or maintain PeerLink. Project code is available under the [MIT License](LICENSE). Dependencies and external services have their own licenses and terms.
