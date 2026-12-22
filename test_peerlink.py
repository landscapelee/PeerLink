"""Offline tests. Run with python -B test_peerlink.py, no model or credentials required."""
from pathlib import Path
import concurrent.futures as cf
import contextlib
import json
import subprocess
import tempfile
import time
import tomllib
import unittest
from unittest import mock
import peerlink as link

ID = "12345678-1234-4567-abcd-123456789012"
SAMPLE = '中文 "test"\n第二行 — $(echo HARMLESS) 🌏'


class Client:
    def __init__(self, config):
        self.n = 0
        self.p = subprocess.Popen([config["command"], *config["args"]], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.request("initialize", {"protocolVersion": "2025-06-18", "clientInfo": {
            "name": "test", "version": "1"}, "capabilities": {}})
        self.p.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        self.p.stdin.flush()

    def request(self, method, params=None):
        self.n += 1
        payload = link.pack(dict(jsonrpc="2.0", id=self.n, method=method, params=params or {}))
        self.p.stdin.write((payload + "\n").encode())
        self.p.stdin.flush()
        answer = json.loads(self.p.stdout.readline())
        assert answer["id"] == self.n
        return answer

    def call(self, name, **kw):
        r = self.request("tools/call", {"name": name, "arguments": kw})["result"]
        if r.get("isError"):
            raise link.Problem(r["content"][0]["text"])
        return json.loads(r["content"][0]["text"])

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
        self.p.stdout.close()


class Tests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name) / "data with 空格"

    def test_live_stdio_two_processes(self):
        a, b = link.init(self.root.parent / "project", self.root, False)
        c = Client(tomllib.loads(a.read_text("utf8"))["mcp_servers"]["peerlink"])
        self.addCleanup(c.close)
        g = Client(json.loads(b.read_text("utf8"))["mcpServers"]["peerlink"])
        self.addCleanup(g.close)
        self.assertEqual(len(c.request("tools/list")["result"]["tools"]), 2)
        self.assertEqual(g.request("ping")["result"], {})
        self.assertEqual(g.request("bad")["error"]["code"], -32601)
        with self.assertRaises(link.Problem):
            c.call("peer_ask", text="not enabled")
        with cf.ThreadPoolExecutor(1) as pool:
            first = pool.submit(g.call, "peer_read", room="lab", wait=3)
            time.sleep(0.25)
            posted = c.call("peer_send", room="lab", text=SAMPLE)
            received = first.result(timeout=4)
        self.assertEqual(received["messages"], [{"id": posted["id"], "text": SAMPLE}])
        self.assertFalse(c.call("peer_read", room="lab")["messages"])
        self.assertFalse(g.call("peer_read", room="another")["messages"])
        self.assertFalse(g.call("peer_read", room="lab", after=received["cursor"])["messages"])
        g.call("peer_send", room="lab", text="返回")
        self.assertEqual(c.call("peer_read", room="lab")["messages"][0]["text"], "返回")

    def test_existing_configs_preserved(self):
        root = self.root.parent / "project"
        (root / ".agents").mkdir(parents=True)
        old = root / ".agents/mcp_config.json"
        old.write_text("original")
        with self.assertRaises(link.Problem):
            link.init(root, self.root, True)
        self.assertEqual(old.read_text(), "original")
        self.assertFalse((root / ".codex/config.toml").exists())

    def test_invalid_arguments(self):
        for arg in ({"room":".."}, {"room":"x","after":-1}, {"room":"x","wait":26},
                    {"room":"x","sender":"agy"}, {"room":"x","wait":True}):
            with self.assertRaises(link.Problem):
                link.invoke(self.root, "codex", True, "peer_read", arg)
        with self.assertRaises(link.Problem):
            link.invoke(self.root, "agy", True, "peer_send", dict(room="x", text=" "))

    def test_ttl(self):
        with mock.patch.object(link.time, "time", return_value=time.time()-86402):
            link.invoke(self.root, "codex", False, "peer_send", dict(room="lab", text="gone"))
        self.assertFalse(link.invoke(self.root, "agy", False, "peer_read", dict(room="lab"))["messages"])

    def test_resume_scoping_and_lock(self):
        with mock.patch.object(link, "run_cli", return_value=(ID, "answer")) as run:
            first = link.invoke(self.root, "codex", True, "peer_ask", {"text":"hi"})
            token = first["conversation"]
            second = link.ask(self.root, "agy", "again", token)
            self.assertEqual(second, first)
            run.assert_called_with("agy", "again", ID, self.root)
            for target, key in (("codex", token), ("agy", ID), ("agy","a"*24)):
                with self.assertRaises(link.Problem):
                    link.ask(self.root, target, "another", key)
            with link.database(self.root) as db, db:
                db.execute("UPDATE sessions SET busy_until=?", (int(time.time())+60,))
            with self.assertRaises(link.Problem):
                link.ask(self.root, "agy", "another", token)
            self.assertEqual(run.call_count, 2)

    def test_recursion(self):
        with mock.patch.dict(link.os.environ, {"PEERLINK_CHILD":"1"}):
            self.assertEqual(len(link.catalog("agy", True)), 2)
            with self.assertRaises(link.Problem):
                link.ask(self.root, "codex", "no")

    def test_refuse_api_key_or_unknown_login(self):
        for target in ("agy", "codex"):
            for status in (b"Logged in using API key", b"unknown", b""):
                with mock.patch.object(link, "binary", return_value=target), mock.patch.object(
                        link.subprocess, "run", return_value=subprocess.CompletedProcess([],0,status,b"")) as run:
                    with self.assertRaises(link.Problem):
                        link.ask(self.root, target, "sample")
                    self.assertEqual(run.call_count, 1)
                    self.assertEqual(run.call_args.args[0][1], "login")
        for cfg in link.configs(self.root, True):
            self.assertNotIn("GEMINI_API_KEY", cfg)

    def test_login_parsing(self):
        for app,text in [("agy",b"Signed in as user@example.org (Google OAuth)."),
                         ("codex",b"Logged in using ChatGPT")]:
            with mock.patch.object(link.subprocess,"run",
                                   return_value=subprocess.CompletedProcess([],0,b"",text)):
                self.assertNotIn("@",link.check_login(app,app,self.root,{}))

    def test_scrubbed_env(self):
        keys = ["OPENAI_API_KEY","GEMINI_API_KEY","CODEX_API_KEY","GOOGLE_APPLICATION_CREDENTIALS",
                "GOOGLE_GEMINI_BASE_URL","OPENAI_BASE_URL","GOOGLE_CLOUD_PROJECT","CODEX_THREAD_ID",
                "CODEX_HOME","CUSTOM_SECRET"]
        with mock.patch.dict(link.os.environ, {key:"fake" for key in keys}):
            self.assertTrue(set(keys).isdisjoint(link.child_env()))

    @mock.patch.dict(link.os.environ, {"GEMINI_API_KEY":"test-placeholder","OPENAI_API_KEY":"fake"})
    def test_cli_protocols(self):
        for target, events in [
            ("codex", [{"type":"thread.started","thread_id":ID},
                       {"type":"item.completed","item":{"type":"reasoning","text":"discard"}},
                       {"type":"item.completed","item":{"type":"agent_message","text":SAMPLE}},
                       {"type":"turn.completed"}]),
            ("agy", [{"event":"init"},{"event":"result","result":{"status":"SUCCESS",
                      "conversation_id":ID,"response":SAMPLE}}])]:
            raw = "\n".join(map(link.pack, events)).encode()
            with mock.patch.object(link, "check_login"), mock.patch.object(link, "binary", return_value=target), mock.patch.object(
                    link.subprocess,"run", return_value=subprocess.CompletedProcess([],0,raw,b"")) as run:
                self.assertEqual(link.run_cli(target, SAMPLE, ID, self.root), (ID, SAMPLE))
                params = run.call_args
                self.assertNotIn(SAMPLE, params.args[0])
                self.assertIn(ID,params.args[0])
                self.assertIn("中文".encode(),params.kwargs["input"])
                self.assertFalse(params.kwargs.get("shell"))
                if target == "agy":
                    cmd = params.args[0]
                    settings=json.loads(cmd[cmd.index("--settings")+1])
                    self.assertEqual(settings["modelProvider"], "")
                    self.assertFalse(settings["useG1Credits"])
                    self.assertIn("mcp(*)",settings["permissions"]["deny"])
                    self.assertIn("--no-server", cmd)
                else:
                    self.assertIn("--ignore-user-config", params.args[0])
                for key in ("OPENAI_API_KEY","GEMINI_API_KEY"):
                    self.assertNotIn(key,params.kwargs["env"])
                self.assertFalse(any("dangerously" in a for a in params.args[0]))
            for code, body, prev in [(1,raw,ID),(0,b"{}",ID),(0,raw,ID[::-1])]:
                with self.assertRaises(link.Problem):
                    link.parse_reply(target,body,code,prev)

    def test_error_status(self):
        for name, event in [("agy", {"event":"result","result":{"status":"ERROR","response":"err"}}),
                            ("codex", {"type":"turn.failed"})]:
            with self.assertRaises(link.Problem):
                link.parse_reply(name,link.pack(event).encode(),0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
