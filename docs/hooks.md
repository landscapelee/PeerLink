# 可选的同步钩子 · Optional client hooks

普通群聊、文件预览和 MCP 桥接可以独立使用。只有主动配置客户端联动时才需要以下步骤。运行前请检查脚本内容，确认当前用户对安装目录有独占写入权。用户级钩子会接收其他项目的事件，脚本只处理已绑定会话及配对请求。绑定后，客户端里输入的消息和最终回复可能发给群里另一位成员。

These user-level hooks are optional. Review the scripts before enabling them. The clients may invoke them across projects. PeerLink handles pairing requests and linked conversations. Use dedicated conversations for shared work, since their prompts and final responses may reach the other group member.

## 准备 · Setup

先编译并打开 PeerLink，创建一个群聊。下方示例假设项目位于 `C:/Tools/PeerLink`，请将命令中的解释器和脚本替换为本机绝对路径。将对应字段合并进现有配置，保留其他钩子。构建程序不会自动注册钩子。

Build and open PeerLink, then create a group. Replace both example paths in each command with your absolute paths. Merge the relevant keys into existing settings and keep other entries. No hooks are installed by the build. Both scripts use the same repository-local database as the app, at `data/peerlink.sqlite`.

## Antigravity App

用户配置文件位于 `~/.gemini/config/hooks.json`。注册后，点「客户端同步」中的「去配对」，在专用的新会话里输入配对码和提问。配对码在十分钟内有效，只使用一次。与群聊的 CLI 会话各自独立。

Merge the following into `~/.gemini/config/hooks.json`. Use **去配对** in the sync panel, then send the single-use code followed by a question in a new app conversation within ten minutes. This is independent of the CLI session used for group replies.

```json
{
  "peerlink-room-sync": {
    "enabled": true,
    "PreInvocation": [
      {
        "type": "command",
        "command": "C:/Tools/PeerLink/.venv/Scripts/python.exe -I -B C:/Tools/PeerLink/agy_hook.py",
        "timeout": 6
      }
    ],
    "Stop": [
      {
        "type": "command",
        "command": "C:/Tools/PeerLink/.venv/Scripts/python.exe -I -B C:/Tools/PeerLink/agy_hook.py",
        "timeout": 6
      }
    ]
  }
}
```

## Codex

用户配置文件位于 `~/.codex/hooks.json`。此项可在桌面端占用已绑定线程时，把待补的群聊文字附到下次提问。请在 Codex 的 `/hooks` 中单独审查对应命令。也可不启用它，使用「复制待补消息」。

For a linked thread held by the desktop client, this hook adds pending group text on your next prompt. Merge into `~/.codex/hooks.json` and review the specific command in /hooks. You can also use the manual copy option.

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "C:/Tools/PeerLink/.venv/Scripts/python.exe -I -B C:/Tools/PeerLink/codex_hook.py",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

## 停用 · Disconnect

在「客户端同步」中点「断开」可终止当前绑定。若要停止接收所有项目的事件，另行停用或移除上述条目。已发送内容仍可能保留在各客户端。

Disconnect a conversation in **客户端同步**. To stop global invocation, disable or remove the entries above as well. Client histories have independent retention policies.
