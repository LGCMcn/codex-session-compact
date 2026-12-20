"""Isolated functional tests; never accesses the real Codex home."""
import json
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
import uuid
from unittest.mock import patch
import compact_session as app


@contextmanager
def database(path):
    connection = sqlite3.connect(path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


class CompactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.out = self.home / 'reports'
        self.tid, self.other = str(uuid.uuid4()), str(uuid.uuid4())
        self.rollout = self.home / 'target.jsonl'
        events = [
            {'type': 'session_meta', 'payload': {'id': self.tid}},
            {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user', 'content': [{'type': 'input_text', 'text': '保留V8基线，下一步调整界面节奏。'}]}},
            {'type': 'response_item', 'payload': {'type': 'function_call_output', 'output': 'x' * 150000}},
            {'type': 'event_msg', 'payload': {'type': 'token_count', 'info': {'last_token_usage': {'input_tokens': 190000}, 'model_context_window': 200000}}},
            {'type': 'event_msg', 'payload': {'type': 'task_complete', 'error': 'invalid_prompt'}}]
        self.original = ''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in events).encode()
        self.rollout.write_bytes(self.original)
        self.summary = self.home / 'summary.md'
        self.summary.write_text('当前基线V8；已完成预览，下一步调整界面节奏；最终导出未验证。', encoding='utf-8')
        with database(self.home / app.DBS[0]) as c:
            c.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,rollout_path TEXT,archived INTEGER,tokens_used INTEGER,updated_at INTEGER,updated_at_ms INTEGER,title TEXT,cwd TEXT)')
            for tid in (self.tid, self.other):
                c.execute('INSERT INTO threads VALUES(?,?,?,?,?,?,?,?)', (tid, str(self.rollout), 1, 190000, 1, 1000, '中文标题', 'D:/project'))
        with database(self.home / app.DBS[1]) as c:
            c.executescript('''
CREATE TABLE thread_items(thread_id TEXT,turn_id TEXT,item_id TEXT,rollout_ordinal INTEGER,created_at_ms INTEGER,item_json TEXT,item_type TEXT,updated_at_ordinal INTEGER,started_at_ms INTEGER,completed_at_ms INTEGER);
CREATE TABLE thread_turns(thread_id TEXT,turn_id TEXT,rollout_ordinal INTEGER,status TEXT,started_at INTEGER,completed_at INTEGER,duration_ms INTEGER,final_agent_item_id TEXT,rollout_byte_offset INTEGER,rollout_end_ordinal INTEGER,rollout_end_byte_offset INTEGER,root_turn_id TEXT);
CREATE TABLE thread_realtime_items(thread_id TEXT,payload TEXT);
CREATE TABLE thread_history_projection_state(thread_id TEXT PRIMARY KEY,next_rollout_byte_offset INTEGER,next_rollout_ordinal INTEGER,items_revision TEXT,items_revision_byte_offset INTEGER);
''')
            for tid in (self.tid, self.other):
                c.execute('INSERT INTO thread_items(thread_id,item_id,item_json) VALUES(?,?,?)', (tid, 'old', 'preserve'))
                c.execute('INSERT INTO thread_turns(thread_id,turn_id,status) VALUES(?,?,?)', (tid, 'oldturn', 'failed'))
                c.execute('INSERT INTO thread_realtime_items VALUES(?,?)', (tid, 'old-live'))
                c.execute('INSERT INTO thread_history_projection_state VALUES(?,?,?,?,?)', (tid, 42, 7, 'old', 42))
        with database(self.home / app.DBS[2]) as c:
            c.execute('CREATE TABLE metadata(thread_id TEXT,payload TEXT)')
            c.execute('INSERT INTO metadata VALUES(?,?)', (self.tid, 'untouched'))

    def rows(self, name, table, tid=None):
        with database(self.home / name) as c:
            return c.execute('SELECT * FROM ' + table + (' WHERE thread_id=?' if tid else ''), (tid,) if tid else ()).fetchall()

    def test_inspect_reads_latest_task_and_usage(self):
        result = app.inspect(self.home, self.tid, self.out)
        report = json.loads(Path(result['report']).read_text(encoding='utf-8'))
        self.assertIn('V8', report['recent_messages'][0]['text'])
        self.assertEqual(report['last_usage']['last_token_usage']['input_tokens'], 190000)
        self.assertEqual(report['recent_errors'][0]['error'], 'invalid_prompt')
        self.assertEqual(self.rollout.read_bytes(), self.original)

    def test_dry_run_changes_no_database_or_rollout(self):
        before = {n: app.digest(self.home / n) for n in app.DBS}
        result = app.compact(self.home, self.tid, self.summary, self.out)
        self.assertFalse(result['applied'])
        self.assertEqual(self.rollout.read_bytes(), self.original)
        self.assertEqual(before, {n: app.digest(self.home / n) for n in app.DBS})
        self.assertFalse(list(self.out.glob('backup-*')))

    def test_apply_backups_projection_and_other_thread_isolation(self):
        tables = (*app.TABLES, 'thread_history_projection_state')
        other_before = {t: self.rows(app.DBS[1], t, self.other) for t in tables}
        state_before = app.thread(self.home, self.tid)
        metadata_before = app.digest(self.home / app.DBS[2])
        result = app.compact(self.home, self.tid, self.summary, self.out, True)
        self.assertTrue(result['applied'])
        self.assertEqual(result['model_reply_test'], 'pending')
        backup = Path(result['backup_dir'])
        self.assertEqual((backup / (self.tid + '.original.jsonl')).read_bytes(), self.original)
        for name in app.DBS:
            with database(backup / name) as c:
                self.assertEqual(c.execute('PRAGMA quick_check').fetchone()[0], 'ok')
        events = [json.loads(line) for line in self.rollout.read_text(encoding='utf-8').splitlines()]
        self.assertEqual(len(events), 3)
        self.assertEqual(events[0]['payload']['id'], self.tid)
        text = events[1]['payload']['replacement_history'][0]['content'][0]['text']
        self.assertIn('当前基线V8', text)
        self.assertIn(str(backup), text)
        self.assertLess(result['compressed_bytes'], len(self.original) // 10)
        after = app.thread(self.home, self.tid)
        self.assertEqual(after['tokens_used'], 0)
        for k in ('title', 'cwd', 'archived', 'rollout_path'):
            self.assertEqual(after[k], state_before[k])
        for table in tables:
            self.assertEqual(other_before[table], self.rows(app.DBS[1], table, self.other))
        self.assertEqual(len(self.rows(app.DBS[1], 'thread_items', self.tid)), 2)
        self.assertEqual(len(self.rows(app.DBS[1], 'thread_turns', self.tid)), 1)
        projection = self.rows(app.DBS[1], 'thread_history_projection_state', self.tid)[0]
        self.assertEqual(projection[1:3], (self.rollout.stat().st_size, 3))
        self.assertEqual(metadata_before, app.digest(self.home / app.DBS[2]))

    def test_database_failure_restores_rollout_and_transactions(self):
        with database(self.home / app.DBS[1]) as c:
            c.execute("CREATE TRIGGER fail_insert BEFORE INSERT ON thread_items BEGIN SELECT RAISE(ABORT, 'injected test failure'); END")
        before = {t: self.rows(app.DBS[1], t) for t in (*app.TABLES, 'thread_history_projection_state')}
        state_before = app.thread(self.home, self.tid)
        with self.assertRaises(sqlite3.IntegrityError):
            app.compact(self.home, self.tid, self.summary, self.out, True)
        self.assertEqual(self.rollout.read_bytes(), self.original)
        self.assertEqual(app.thread(self.home, self.tid), state_before)
        for table, rows in before.items():
            self.assertEqual(self.rows(app.DBS[1], table), rows)
        manifest = json.loads(next(self.out.glob('backup-*/manifest.json')).read_text(encoding='utf-8'))
        self.assertEqual(manifest['status'], 'rolled_back')

    def test_refuses_unarchived_target(self):
        with database(self.home / app.DBS[0]) as c:
            c.execute('UPDATE threads SET archived=0 WHERE id=?', (self.tid,))
        with self.assertRaisesRegex(ValueError, 'Archive'):
            app.compact(self.home, self.tid, self.summary, self.out, True)
        self.assertEqual(self.rollout.read_bytes(), self.original)

    def test_refuses_self_rewrite(self):
        with patch.dict(os.environ, {'CODEX_THREAD_ID': self.tid}):
            with self.assertRaisesRegex(ValueError, 'executing thread'):
                app.compact(self.home, self.tid, self.summary, self.out, True)

    def test_refuses_mismatched_metadata(self):
        self.rollout.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': self.other}}), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'metadata'):
            app.compact(self.home, self.tid, self.summary, self.out, True)

    def test_refuses_unknown_schema(self):
        with database(self.home / app.DBS[1]) as c:
            c.execute('DROP TABLE thread_realtime_items')
        with self.assertRaisesRegex(ValueError, 'Unsupported schema'):
            app.compact(self.home, self.tid, self.summary, self.out, True)
        self.assertEqual(self.rollout.read_bytes(), self.original)

    def test_refuses_empty_summary(self):
        self.summary.write_text('  ', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'nonempty'):
            app.compact(self.home, self.tid, self.summary, self.out, True)

    def test_windows_replace_fallback(self):
        with patch.object(app.os, 'replace', side_effect=PermissionError('synthetic retained handle')):
            app.write_live(self.rollout, b'new checkpoint\n')
        self.assertEqual(self.rollout.read_bytes(), b'new checkpoint\n')
        self.assertFalse(list(self.home.glob('*.local-compact-*')))


if __name__ == '__main__':
    unittest.main(verbosity=2)
