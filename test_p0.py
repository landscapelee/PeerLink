"""Tests for P0 discussion upgrades: blind Round 1, modes, early-stop, timeouts, retry, clipping, Markdown."""
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import codex_sync as cs
import discussion as d
import group_chat as g
import materials as mat
import peerlink as pl
import peerlink_ui as ui

HERE = Path(__file__).resolve().parent


class P0BackendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with pl.database(self.root) as init_db:
            pl.timeline(init_db)
            g.setup(init_db)
            d.setup(init_db)
        self.db = sqlite3.connect(self.root / 'peerlink.sqlite', timeout=15)
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.chat = 'c' * 24
        self.lock = threading.RLock()
        self.opt = {
            'codex': dict(model='example-model', effort='xhigh'),
            'agy': dict(model='example-peer', effort='xhigh'),
        }
        p = patch.object(d, 'GAP', 0)
        p.start()
        self.addCleanup(p.stop)

    def test_schema_migration_preserves_old_room_details(self):
        old_root = self.root / 'legacy'
        old_root.mkdir()
        db = sqlite3.connect(old_root / 'peerlink.sqlite')
        self.addCleanup(db.close)
        g.setup(db)
        db.execute(
            "CREATE TABLE room_details (post INTEGER PRIMARY KEY, round_no INTEGER, rounds INTEGER, model TEXT, effort TEXT, note TEXT)"
        )
        db.execute(
            "INSERT INTO room_posts(id,chat,batch,member,recipient,body,state,created) VALUES(1,?,?,?,?,?,'ok',?)",
            (self.chat, 'b' * 24, 'me', 'both', 'old question', int(time.time() * 1000))
        )
        db.execute("INSERT INTO room_details VALUES(1,0,2,'','','start')")
        db.commit()
        d.setup(db)
        cols = {r[1] for r in db.execute("PRAGMA table_info(room_details)")}
        self.assertTrue({'mode', 'blocker'}.issubset(cols))
        data = g.export(db)
        d.details(db, data)
        self.assertEqual(data[self.chat][0]['note'], 'start')
        self.assertEqual(data[self.chat][0]['mode'], '')
        self.assertEqual(data[self.chat][0]['blocker'], '')

    def test_blind_round1_parallel_and_round2_cross_visibility(self):
        barrier = threading.Barrier(2, timeout=4)
        calls = []
        calls_lock = threading.Lock()
        round1_seen = {}

        def fake_cli(target, message, native, root, option=None):
            with calls_lock:
                calls.append((target, message, native))
                idx = len(calls)
            if native is None:
                # Both Round 1 participants MUST reach this barrier concurrently.
                barrier.wait()
                with calls_lock:
                    round1_seen[target] = message
                reply = f'BLIND_R1_{target.upper()}'
            else:
                reply = f'ROUND_{idx}_{target.upper()}'
            uid = '12345678-1234-4567-abcd-12345678901' + ('1' if target == 'codex' else '2')
            return (native or uid, reply)

        pkg = mat.bundle([dict(name='spec.md', body='SHARED_SPEC_BODY', partial=False)], [0], '')
        job = d.Discussion(self.lock, self.db, self.chat, '核心问题', 'both', 'codex', 3, self.opt, packet=pkg, mode='blind')
        with patch.object(pl, 'run_cli', side_effect=fake_cli):
            job.run(self.root)

        self.assertEqual(len(calls), 6)
        self.assertEqual(job.state()['done'], 6)
        # Round 1: both ran in parallel, saw user question and materials, neither saw the other.
        self.assertIn('核心问题', round1_seen['codex'])
        self.assertIn('核心问题', round1_seen['agy'])
        self.assertIn('SHARED_SPEC_BODY', round1_seen['codex'])
        self.assertIn('SHARED_SPEC_BODY', round1_seen['agy'])
        self.assertNotIn('BLIND_R1_AGY', round1_seen['codex'])
        self.assertNotIn('BLIND_R1_CODEX', round1_seen['agy'])
        self.assertIn('独立盲写', round1_seen['codex'])
        self.assertIn('独立盲写', round1_seen['agy'])

        # Round 2 calls are indices 2 (codex) and 3 (agy).
        r2_codex = calls[2]
        r2_agy = calls[3]
        self.assertEqual(r2_codex[0], 'codex')
        self.assertEqual(r2_agy[0], 'agy')
        self.assertIn('BLIND_R1_AGY', r2_codex[1])
        self.assertNotIn('BLIND_R1_CODEX', r2_codex[1])
        # Second speaker MUST see first speaker's blind R1 AND first speaker's R2, without echoing its own R1.
        self.assertIn('BLIND_R1_CODEX', r2_agy[1])
        self.assertIn('ROUND_3_CODEX', r2_agy[1])
        self.assertNotIn('BLIND_R1_AGY', r2_agy[1])
        self.assertNotIn('SHARED_SPEC_BODY', r2_codex[1])
        self.assertNotIn('SHARED_SPEC_BODY', r2_agy[1])

        # Round 3 calls (indices 4 and 5) should only carry delta since Round 2.
        self.assertNotIn('BLIND_R1_CODEX', calls[5][1])
        self.assertIn('ROUND_5_CODEX', calls[5][1])

    def test_blind_round1_single_round_followup_visibility(self):
        calls = []
        calls_lock = threading.Lock()

        def fake_cli(target, message, native, root, option=None):
            with calls_lock:
                calls.append((target, message, native))
            uid = '12345678-1234-4567-abcd-12345678901' + ('1' if target == 'codex' else '2')
            return (native or uid, f'FIRST_{target}' if native is None else f'NEXT_{target}')

        with patch.object(pl, 'run_cli', side_effect=fake_cli):
            d.Discussion(self.lock, self.db, self.chat, '问题一', 'both', 'codex', 1, self.opt, mode='blind').run(self.root)
            d.Discussion(self.lock, self.db, self.chat, '问题二', 'both', 'codex', 1, self.opt, mode='standard').run(self.root)

        self.assertEqual(len(calls), 4)
        follow_codex, follow_agy = calls[2], calls[3]
        self.assertIn('FIRST_agy', follow_codex[1])
        self.assertIn('问题二', follow_codex[1])
        self.assertIn('FIRST_codex', follow_agy[1])
        self.assertIn('NEXT_codex', follow_agy[1])
        self.assertNotIn('FIRST_agy', follow_agy[1])

    def test_blind_round1_desktop_linked_codex_as_second(self):
        # Seed a group post and enable Codex desktop link.
        with self.db:
            d.post(self.db, self.chat, 'seed0000' * 3, 'me', 'both', 'init', 0, 1, note='start')
            self.db.execute(
                "INSERT INTO client_links VALUES(?,'codex','01010101-0000-0000-0000-000000000000',1,'已连接',?)",
                (self.chat, int(time.time() * 1000))
            )
        codex_prompts = []

        def fake_respond(root, db, chat, pid, text, materials, option, pictures=(), sync_cursor=None):
            codex_prompts.append(text)
            mark = pid if sync_cursor is None else sync_cursor
            with db:
                cs.update(db, chat, '01010101-0000-0000-0000-000000000000', '群内回复已同步', mark)
            return dict(text=f'CODEX_DESKTOP_{len(codex_prompts)}', conversation=None)

        def fake_agy(target, message, native, root, option=None):
            return (native or '12345678-1234-4567-abcd-123456789012', 'AGY_R1' if native is None else 'AGY_R2')

        job = d.Discussion(self.lock, self.db, self.chat, '盲写同步测试', 'both', 'agy', 2, self.opt, mode='blind')
        with patch.object(cs, 'respond', side_effect=fake_respond), patch.object(pl, 'run_cli', side_effect=fake_agy):
            job.run(self.root)

        self.assertEqual(len(codex_prompts), 2)
        self.assertNotIn('AGY_R1', codex_prompts[0])
        self.assertIn('AGY_R1', codex_prompts[1])
        self.assertIn('AGY_R2', codex_prompts[1])
        self.assertNotIn('CODEX_DESKTOP_1', codex_prompts[1])

    def test_adversarial_and_converge_prompts(self):
        prompts = []

        def fake_cli(target, message, native, root, option=None):
            prompts.append((target, message))
            uid = '12345678-1234-4567-abcd-12345678901' + ('1' if target == 'codex' else '2')
            return (native or uid, f'reply-{len(prompts)}')

        with patch.object(pl, 'run_cli', side_effect=fake_cli):
            d.Discussion(self.lock, self.db, self.chat, '评审方案', 'both', 'agy', 2, self.opt, mode='adversarial').run(self.root)

        self.assertEqual([t for t, _ in prompts], ['agy', 'codex', 'agy', 'codex'])
        self.assertIn('红蓝对抗·提案方', prompts[0][1])
        self.assertIn('红蓝对抗·质疑方', prompts[1][1])
        self.assertIn('逐条正面回应质疑方', prompts[2][1])
        self.assertIn('最后一次发言', prompts[3][1])

        prompts.clear()
        chat2 = 'd' * 24
        with patch.object(pl, 'run_cli', side_effect=fake_cli):
            d.Discussion(self.lock, self.db, chat2, '帮我做决策', 'both', 'codex', 2, self.opt, mode='converge').run(self.root)
        self.assertIn('决策收敛', prompts[0][1])
        self.assertIn('1–3 个具体下一步', prompts[-1][1])

        with self.assertRaises(pl.Problem):
            d.Discussion(self.lock, self.db, 'e' * 24, 'bad', 'both', 'codex', 1, self.opt, mode='invalid')

    def pause_and_cancel(self, job):
        worker = threading.Thread(target=job.run, args=(self.root,), daemon=True)
        worker.start()
        try:
            with job.wake:
                self.assertTrue(job.wake.wait_for(lambda: job.paused or job.finished, timeout=5))
                self.assertTrue(job.paused)
                self.assertFalse(job.finished or job.stopped)
        finally:
            job.control('stop')
            worker.join(5)
        self.assertFalse(worker.is_alive())

    def test_early_stop_on_blocker_serial_and_blind(self):
        calls = []

        def fake_serial(target, message, native, root, option=None):
            calls.append(target)
            return ('12345678-1234-4567-abcd-123456789011',
                    '我没看到你说的本地视频文件。\n[NEED_USER: 请通过“只读路径”附上视频]')

        job = d.Discussion(self.lock, self.db, self.chat, '看看这个视频', 'both', 'codex', 3, self.opt, mode='standard')
        with patch.object(pl, 'run_cli', side_effect=fake_serial):
            self.pause_and_cancel(job)

        # Stopped immediately after 1st reply instead of burning 6 calls!
        self.assertEqual(len(calls), 1)
        self.assertTrue(job.stopped)
        self.assertEqual(job.blocker, '请通过“只读路径”附上视频')
        data = g.export(self.db)
        d.details(self.db, data)
        last_post = data[self.chat][0]
        self.assertEqual(last_post['question'], '我没看到你说的本地视频文件。')
        self.assertNotIn('[NEED_USER', last_post['question'])
        self.assertEqual(last_post['blocker'], '请通过“只读路径”附上视频')

        # Blind Round 1: both R1 finish, Rounds 2-3 wait for the user to resume or cancel.
        blind_calls = []
        chat2 = 'f' * 24

        def fake_blind(target, message, native, root, option=None):
            blind_calls.append(target)
            uid = '12345678-1234-4567-abcd-12345678901' + ('1' if target == 'codex' else '2')
            if target == 'codex':
                return (uid, '缺少附件。\n[NEED_USER: 请补充参考文件]')
            return (uid, '我也需要附件才能分析。')

        job2 = d.Discussion(self.lock, self.db, chat2, '讨论附件', 'both', 'codex', 3, self.opt, mode='blind')
        with patch.object(pl, 'run_cli', side_effect=fake_blind):
            self.pause_and_cancel(job2)
        self.assertEqual(len(blind_calls), 2)
        self.assertEqual(job2.blocker, '请补充参考文件')

    def test_dynamic_timeouts_and_stale_threshold(self):
        self.assertEqual(pl.timeout_for({'effort': 'low'}), 180)
        self.assertEqual(pl.timeout_for({'effort': 'medium'}), 240)
        self.assertEqual(pl.timeout_for({'effort': 'high'}), 330)
        self.assertEqual(pl.timeout_for({'effort': 'xhigh'}), 450)
        self.assertEqual(pl.timeout_for({'effort': 'max'}), 540)
        self.assertEqual(pl.timeout_for({'effort': 'xhigh'}, pictures=('img',)), 510)
        self.assertGreaterEqual(pl.STALE_MS, 600000)

        with patch.object(pl, 'check_login'), patch.object(pl, 'binary', return_value='agy'), \
             patch.object(pl, 'parse_reply', return_value=('12345678-1234-4567-abcd-123456789011', 'ok')), \
             patch.object(pl.subprocess, 'run') as sp:
            pl.run_cli('agy', 'hi', None, self.root, {'model': 'example-peer', 'effort': 'xhigh'})
            argv = sp.call_args.args[0]
            self.assertIn('440s', argv)
            self.assertEqual(sp.call_args.kwargs['timeout'], 450)

        # A waiting post that has been running for 300s (xhigh) must NOT be killed by group.setup().
        with self.db:
            self.db.execute(
                "INSERT INTO room_posts(chat,batch,member,recipient,body,state,created) VALUES(?,?,?,?,?,'waiting',?)",
                (self.chat, 'a' * 24, 'agy', 'both', '', int(time.time() * 1000) - 300000)
            )
        g.setup(self.db)
        self.assertEqual(self.db.execute("SELECT state FROM room_posts WHERE chat=?", (self.chat,)).fetchone()[0], 'waiting')

    def test_single_turn_retry_and_blind_partial_retry(self):
        # Parallel blind R1 where codex fails and agy succeeds.
        def fail_codex(target, message, native, root, option=None):
            if target == 'codex':
                raise pl.Problem('模拟超时')
            return ('12345678-1234-4567-abcd-123456789012', 'AGY_OK')

        job = d.Discussion(self.lock, self.db, self.chat, '需要重试的问题', 'both', 'codex', 2, self.opt, mode='blind')
        with patch.object(pl, 'run_cli', side_effect=fail_codex):
            job.run(self.root)

        rows = self.db.execute("SELECT id, member, state FROM room_posts WHERE chat=? ORDER BY id", (self.chat,)).fetchall()
        codex_pid = next(r['id'] for r in rows if r['member'] == 'codex')
        self.assertEqual(next(r['state'] for r in rows if r['id'] == codex_pid), 'error')

        retry_seen = []

        def retry_ok(target, message, native, root, option=None):
            retry_seen.append((target, message))
            return ('12345678-1234-4567-abcd-123456789011', 'CODEX_RETRIED_OK')

        info = d.prepare_retry(self.db, self.chat, codex_pid, self.opt)
        with patch.object(pl, 'run_cli', side_effect=retry_ok):
            d.run_retry(self.root, info)

        # Retried blind Round 1 post still stayed blind to AGY_OK!
        self.assertEqual(len(retry_seen), 1)
        self.assertNotIn('AGY_OK', retry_seen[0][1])
        self.assertIn('需要重试的问题', retry_seen[0][1])
        updated = self.db.execute("SELECT state, body FROM room_posts WHERE id=?", (codex_pid,)).fetchone()
        self.assertEqual(updated['state'], 'ok')
        self.assertEqual(updated['body'], 'CODEX_RETRIED_OK')

        # Follow-up should now deliver retried CODEX_RETRIED_OK to agy!
        follow_seen = []
        with patch.object(pl, 'run_cli', side_effect=lambda t, m, n, r, o=None: (follow_seen.append((t, m)), (n or '12345678-1234-4567-abcd-123456789012', 'done'))[1]):
            d.Discussion(self.lock, self.db, self.chat, '@Antigravity 综合一下', 'both', 'codex', 1, self.opt).run(self.root)
        self.assertIn('CODEX_RETRIED_OK', follow_seen[0][1])

        # Cannot retry an ok post.
        with self.assertRaises(pl.Problem):
            d.prepare_retry(self.db, self.chat, codex_pid, self.opt)

    def test_unlinked_blind_retry_preserves_prior_session_and_desktop_fresh_keeps_materials(self):
        # Prior turn establishes native CLI sessions for both codex and agy (no desktop link).
        first_uid = {'codex': '12345678-1234-4567-abcd-123456789011', 'agy': '12345678-1234-4567-abcd-123456789012'}
        with patch.object(pl, 'run_cli', side_effect=lambda t, m, n, r, o=None: (n or first_uid[t], f'OLD_{t}')):
            d.Discussion(self.lock, self.db, self.chat, '早先的问题', 'both', 'codex', 1, self.opt, mode='standard').run(self.root)

        # New blind round: codex succeeds, agy fails.
        def fail_agy(target, message, native, root, option=None):
            if target == 'agy':
                raise pl.Problem('模拟超时')
            return (native or first_uid[target], 'CODEX_BLIND_SECRET')

        with patch.object(pl, 'run_cli', side_effect=fail_agy):
            d.Discussion(self.lock, self.db, self.chat, '第二轮盲写主题', 'both', 'codex', 2, self.opt, mode='blind').run(self.root)

        agy_err_pid = self.db.execute(
            "SELECT id FROM room_posts WHERE chat=? AND member='agy' AND state='error' ORDER BY id DESC LIMIT 1",
            (self.chat,)
        ).fetchone()[0]
        retry_calls = []

        def ok_retry(target, message, native, root, option=None):
            retry_calls.append((target, message, native))
            return (native or first_uid[target], 'AGY_RETRIED_WITH_SESSION')

        info = d.prepare_retry(self.db, self.chat, agy_err_pid, self.opt)
        with patch.object(pl, 'run_cli', side_effect=ok_retry):
            d.run_retry(self.root, info)

        self.assertEqual(len(retry_calls), 1)
        # Must preserve existing agy CLI session (not None!) and remain blind to CODEX_BLIND_SECRET.
        self.assertEqual(retry_calls[0][2], first_uid['agy'])
        self.assertNotIn('CODEX_BLIND_SECRET', retry_calls[0][1])
        self.assertIn('第二轮盲写主题', retry_calls[0][1])

        # Desktop-linked Codex blind retry (fresh=True) MUST still receive materials shared before cutoff.
        chat2 = '8' * 24
        with self.db:
            pid0 = d.post(self.db, chat2, 'seed0000' * 3, 'me', 'both', '先看资料', 0, 1, note='start')
            mat.store(self.db, pid0, mat.bundle([dict(name='doc.md', body='CRITICAL_PDF_TEXT', partial=False)], [0], ''))
            self.db.execute(
                "INSERT INTO client_links VALUES(?,'codex','01010101-0000-0000-0000-000000000000',?,'已连接',?)",
                (chat2, pid0, int(time.time() * 1000))
            )
            self.db.execute("INSERT INTO client_files VALUES(?,?)", (chat2, pid0))
        with patch.object(cs, 'respond', side_effect=pl.Problem('timeout')), \
             patch.object(pl, 'run_cli', return_value=(first_uid['agy'], 'AGY_PEER_SECRET')):
            d.Discussion(self.lock, self.db, chat2, '基于资料盲写', 'both', 'codex', 2, self.opt, mode='blind').run(self.root)
        err_codex_pid = self.db.execute(
            "SELECT id FROM room_posts WHERE chat=? AND member='codex' AND state='error'", (chat2,)
        ).fetchone()[0]
        fresh_calls = []
        info2 = d.prepare_retry(self.db, chat2, err_codex_pid, self.opt)
        with patch.object(pl, 'run_cli', side_effect=lambda t, m, n, r, o=None: (fresh_calls.append((m, n)), (first_uid['codex'], 'FRESH_OK'))[1]):
            d.run_retry(self.root, info2)
        self.assertEqual(len(fresh_calls), 1)
        self.assertIsNone(fresh_calls[0][1])
        self.assertNotIn('AGY_PEER_SECRET', fresh_calls[0][0])
        self.assertIn('CRITICAL_PDF_TEXT', fresh_calls[0][0])

    def test_smart_latest_reserve_does_not_needlessly_clip(self):
        # User sends a short 20-char message, followed by a 7500-char codex reply.
        with self.db:
            d.post(self.db, self.chat, 'b' * 24, 'me', 'both', '请仔细分析这个问题', 0, 1, note='start')
            pid_c = d.post(self.db, self.chat, 'b' * 24, 'codex', 'both', '', 1, 1)
            self.db.execute("UPDATE room_posts SET state='ok', body=?, token='a'*24 WHERE id=?", ('论' * 7500, pid_c))
            pid_a = d.post(self.db, self.chat, 'b' * 24, 'agy', 'both', '', 1, 1)
        msg, _, shortened = d.context(self.db, self.chat, 'agy', pid_a, 1, 1, True, 'both')
        self.assertFalse(shortened)
        self.assertIn('论' * 7500, msg)
        self.assertIn('请仔细分析这个问题', msg)

        # Long 4800-char user message + 9000-char codex reply: user message MUST still survive intact.
        chat2 = '9' * 24
        long_user = '用' * 4800
        with self.db:
            d.post(self.db, chat2, 'b' * 24, 'me', 'both', long_user, 0, 1, note='start')
            pid_c2 = d.post(self.db, chat2, 'b' * 24, 'codex', 'both', '', 1, 1)
            self.db.execute("UPDATE room_posts SET state='ok', body=?, token='b'*24 WHERE id=?", ('答' * 9000, pid_c2))
            pid_a2 = d.post(self.db, chat2, 'b' * 24, 'agy', 'both', '', 1, 1)
        msg2, _, shortened2 = d.context(self.db, chat2, 'agy', pid_a2, 1, 1, True, 'both')
        self.assertTrue(shortened2)
        self.assertIn(long_user, msg2)
        self.assertLessEqual(len(msg2), pl.MAX_TEXT)

    def test_ui_group_mode_and_retry_roundtrip(self):
        msgs = []
        done_ev = threading.Event()

        def capture(m):
            msgs.append(m)
            if m.get('type') == 'done':
                done_ev.set()

        orig_root, orig_reader = ui.ROOT, ui.READER
        ui.ROOT = self.root
        ui.READER = self.db
        ui.WORKING.clear()
        ui.JOBS.clear()
        ui.LAST = None
        ui.MODELS.clear()
        ui.PREFS.clear()
        self.addCleanup(lambda: (setattr(ui, 'ROOT', orig_root), setattr(ui, 'READER', orig_reader), ui.WORKING.clear(), ui.JOBS.clear()))

        def fail_once(target, message, native, root, option=None):
            if target == 'agy':
                raise pl.Problem('临时网络超时')
            return ('12345678-1234-4567-abcd-123456789011', 'CODEX_DONE')

        with patch.object(ui, 'send', side_effect=capture):
            with patch.object(pl, 'run_cli', side_effect=fail_once):
                ui.command({'op': 'group', 'chat': self.chat, 'to': 'both', 'first': 'codex', 'mode': 'blind', 'rounds': 2, 'text': '测试UI盲写'})
                self.assertTrue(done_ev.wait(5))

            snap = next(m for m in reversed(msgs) if m.get('type') == 'snapshot')
            self.assertIn('timeouts', snap)
            self.assertEqual(snap['timeouts']['xhigh'], 450)
            ui.snapshot(True)
            turns = msgs[-1]['records'][0]['turns']
            err_turn = next(t for t in turns if t['status'] == 'error')
            self.assertEqual(err_turn['sender'], 'agy')

            # Now retry the failed turn via UI op='retry'.
            done_ev.clear()
            with patch.object(pl, 'run_cli', return_value=('12345678-1234-4567-abcd-123456789012', 'AGY_RETRIED')):
                ui.command({'op': 'retry', 'chat': self.chat, 'pid': err_turn['seq']})
                self.assertTrue(done_ev.wait(5))

            accepted_retry = [m for m in msgs if m.get('type') == 'accepted' and m.get('retry')]
            self.assertEqual(len(accepted_retry), 1)
            ui.snapshot(True)
            turns_after = msgs[-1]['records'][0]['turns']
            retried = next(t for t in turns_after if t['seq'] == err_turn['seq'])
            self.assertEqual(retried['status'], 'ok')
            self.assertEqual(retried['question'], 'AGY_RETRIED')


@unittest.skipUnless(shutil.which('node'), 'Node.js is needed for Markdown renderer tests')
class MarkdownRendererTests(unittest.TestCase):
    def render(self, markdown_text):
        html = (HERE / 'view.html').read_text(encoding='utf-8')
        js_part = html[html.index('function renderInline('):html.index('function bodyFor(')]
        harness = r"""
function makeNode(tag, cl='', text='') {
  const node = {
    tag, className: cl, children: [], title: '', onclick: null,
    append(...items) {
      for (const it of items) {
        if (typeof it === 'string') this.children.push({type: 'text', text: it});
        else this.children.push(it);
      }
    }
  };
  if (text) node.children.push({type: 'text', text});
  return node;
}
function el(tag, cl='', text='') { return makeNode(tag, cl, text); }
function btn(n, label, act, cl='') { const b = makeNode('button', cl, label); b.onclick = act; return b; }
function copy(x) {}
function say(x) {}
""" + js_part + """
const root = makeNode('div', 'body');
formatted(root, """ + json.dumps(markdown_text) + """);
console.log(JSON.stringify(root));
"""
        out = subprocess.check_output(['node', '-'], input=harness.encode('utf-8'), timeout=10)
        return json.loads(out.decode('utf-8'))

    def find_all(self, node, tag):
        res = []
        if node.get('tag') == tag:
            res.append(node)
        for ch in node.get('children', []):
            if isinstance(ch, dict) and 'tag' in ch:
                res.extend(self.find_all(ch, tag))
        return res

    def text_of(self, node):
        if node.get('type') == 'text':
            return node['text']
        return ''.join(self.text_of(ch) for ch in node.get('children', []))

    def test_tables_quotes_links_math_and_xss_safety(self):
        sample = (
            "## 一、对比表\n"
            "| 方案 | 成本 | 公式 |\n"
            "|---|---|---|\n"
            "| **纯代码** | $100 | $L=\\sqrt{D\\tau}$ |\n"
            "| [参考链接](https://example.com/a) | `low` | \\(h\\nu \\ge E_g\\) |\n\n"
            "> 引用结论：*不要*盲信 <img src=x onerror=alert(1)>\n\n"
            "---\n"
            "$$\nE = mc^2\n$$\n"
        )
        tree = self.render(sample)
        tables = self.find_all(tree, 'table')
        self.assertEqual(len(tables), 1)
        ths = [self.text_of(x) for x in self.find_all(tables[0], 'th')]
        self.assertEqual(ths, ['方案', '成本', '公式'])
        tds = [self.text_of(x) for x in self.find_all(tables[0], 'td')]
        self.assertEqual(tds[0], '纯代码')
        self.assertEqual(tds[1], '$100')
        # Currency $100 must NOT become .mathinline; actual math expressions MUST become .mathinline.
        math_inlines = [self.text_of(x) for x in self.find_all(tree, 'span') if x.get('className') == 'mathinline']
        self.assertEqual(math_inlines, [r'L=\sqrt{D\tau}', r'h\nu \ge E_g'])
        # Block math, quote, hr, link, and zero XSS tags.
        math_blocks = [self.text_of(x) for x in self.find_all(tree, 'div') if x.get('className') == 'mathblock']
        self.assertEqual(math_blocks, ['E = mc^2'])
        self.assertEqual(len(self.find_all(tree, 'blockquote')), 1)
        self.assertEqual(len(self.find_all(tree, 'hr')), 1)
        links = [x for x in self.find_all(tree, 'span') if x.get('className') == 'mdlink']
        self.assertEqual(len(links), 1)
        self.assertIn('https://example.com/a', links[0]['title'])
        # Raw HTML injection is NEVER turned into an <img> element.
        self.assertEqual(self.find_all(tree, 'img'), [])
        self.assertIn('<img src=x onerror=alert(1)>', self.text_of(tree))

    def test_katex_unicode_chinese_math_and_trust_disabled(self):
        script = r"""
const fs = require('fs'), vm = require('vm');
const html = fs.readFileSync('view.html', 'utf8');
const vendor = html.match(/<script id="math-engine">([\s\S]*?)<\/script>/)[1];
const fn = html.slice(html.indexOf('function renderFormula('), html.indexOf('function splitCells('));
const ctx = {
  el(tag, cl='') {
    return { tag, className: cl, children: [], innerHTML: '', title: '',
      append(x) { this.children.push(x); },
      replaceChildren() { this.children = []; this.innerHTML = ''; } };
  }
};
vm.runInNewContext(vendor + '\n' + fn, ctx);
const realRender = ctx.katex.render;
ctx.katex.render = (tex, dst, opts) => { dst.innerHTML = ctx.katex.renderToString(tex, opts); };
const okCases = ['\\tau_{有效}', '100\\text{℃}', 'E_{禁带}=1.1\\,eV', 'v=\\frac{距离}{时间}'];
const rendered = okCases.map(c => ({ c, html: ctx.renderFormula(c, false).innerHTML }));
const unsafeHref = ctx.renderFormula('\\href{javascript:alert(1)}{click}', false);
const unsafeHtml = ctx.renderFormula('\\htmlClass{evil}{x}', false);
console.log(JSON.stringify({ rendered, unsafeHrefHtml: unsafeHref.innerHTML, unsafeHtmlHtml: unsafeHtml.innerHTML }));
"""
        res = json.loads(subprocess.check_output(['node', '-'], cwd=HERE, input=script.encode('utf-8'), timeout=10).decode('utf-8'))
        for item in res['rendered']:
            with self.subTest(formula=item['c']):
                self.assertIn('<math', item['html'])
        # trust: false MUST block executable links/classes (no href= or <a> tag; \htmlClass rejected).
        self.assertNotIn('href=', res['unsafeHrefHtml'].lower())
        self.assertNotRegex(res['unsafeHrefHtml'].lower(), r'<a[\s>]')
        self.assertNotIn('evil', res['unsafeHtmlHtml'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
