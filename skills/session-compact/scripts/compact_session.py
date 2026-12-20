"""Inspect or locally compact an archived Codex thread; standard library only."""
import argparse
import collections
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import uuid

DBS = ('state_5.sqlite', 'thread_history_1.sqlite', 'turn_metadata_1.sqlite')
TABLES = ('thread_items', 'thread_turns', 'thread_realtime_items')


def dump(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def connect(home, name, readonly=False):
    p = (Path(home) / name).resolve()
    if not p.is_file():
        raise ValueError('Missing database: ' + str(p))
    c = sqlite3.connect(p.as_uri() + '?mode=ro', uri=True, timeout=30) if readonly else sqlite3.connect(p, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def thread(home, tid):
    uuid.UUID(tid)
    c = connect(home, DBS[0], True)
    try:
        row = c.execute('SELECT * FROM threads WHERE id=?', (tid,)).fetchone()
        if row is None:
            raise ValueError('Thread not found: ' + tid)
        return dict(row)
    finally:
        c.close()


def inspect(home, tid, out):
    row = thread(home, tid)
    p = Path(row['rollout_path'])
    recent = collections.deque(maxlen=18)
    errors = collections.deque(maxlen=8)
    counts = collections.Counter()
    last_usage = None
    last_compaction = None
    with p.open(encoding='utf-8') as source:
        for ordinal, line in enumerate(source):
            d = json.loads(line)
            counts[d['type']] += 1
            v = d.get('payload', {})
            if d['type'] == 'compacted':
                last_compaction = ordinal
            if d['type'] == 'event_msg':
                if v.get('type') == 'token_count':
                    info = v.get('info') or {}
                    last_usage = {k: info.get(k) for k in ('last_token_usage', 'model_context_window')}
                if v.get('type') == 'task_complete' and v.get('error'):
                    errors.append({'turn_id': v.get('turn_id'), 'error': v['error']})
            if d['type'] == 'response_item' and v.get('type') == 'message' and v.get('role') in ('user', 'assistant'):
                text = '\n'.join(x.get('text', '') for x in v.get('content', []) if x.get('type') in ('input_text', 'output_text'))
                if text.strip() and not text.lstrip().startswith(('<environment_context>', '<permissions')):
                    recent.append({'ordinal': ordinal, 'role': v['role'], 'text': text[:10000], 'truncated': len(text) > 10000})
    value = {'thread': {k: row.get(k) for k in ('id', 'title', 'cwd', 'archived', 'rollout_path', 'tokens_used', 'updated_at')},
             'rollout_bytes': p.stat().st_size, 'event_counts': dict(counts), 'last_compaction_ordinal': last_compaction,
             'last_usage': last_usage, 'recent_errors': list(errors), 'recent_messages': list(recent)}
    Path(out).mkdir(parents=True, exist_ok=True)
    dump(Path(out) / 'inspection.json', value)
    return {k: value[k] for k in ('rollout_bytes', 'last_usage', 'recent_errors')} | {'report': str(Path(out) / 'inspection.json')}


def validate_schema(home):
    required = {
        DBS[0]: {'threads': {'id', 'rollout_path', 'archived', 'tokens_used', 'updated_at', 'updated_at_ms'}},
        DBS[1]: {
            'thread_items': {'thread_id', 'turn_id', 'item_id', 'rollout_ordinal', 'created_at_ms', 'item_json', 'item_type', 'updated_at_ordinal', 'started_at_ms', 'completed_at_ms'},
            'thread_turns': {'thread_id', 'turn_id', 'rollout_ordinal', 'status', 'started_at', 'completed_at', 'duration_ms', 'final_agent_item_id', 'rollout_byte_offset', 'rollout_end_ordinal', 'rollout_end_byte_offset', 'root_turn_id'},
            'thread_realtime_items': {'thread_id'},
            'thread_history_projection_state': {'thread_id', 'next_rollout_byte_offset', 'next_rollout_ordinal', 'items_revision', 'items_revision_byte_offset'}},
        DBS[2]: {}}
    for name, tables in required.items():
        c = connect(home, name, True)
        try:
            for table, columns in tables.items():
                actual = {r['name'] for r in c.execute('PRAGMA table_info(' + table + ')')}
                if not columns <= actual:
                    raise ValueError('Unsupported schema: ' + name + '/' + table)
        finally:
            c.close()


def checkpoint(meta, tid, summary, now):
    ms = int(now * 1000)
    turn_id, mid, cid = str(uuid.uuid4()), 'msg_local_' + uuid.uuid4().hex, str(uuid.uuid4())
    stamp = dt.datetime.fromtimestamp(now, dt.timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    msg = {'type': 'message', 'id': mid, 'role': 'assistant', 'phase': 'final_answer',
           'content': [{'type': 'output_text', 'text': summary}],
           'internal_chat_message_metadata_passthrough': {'turn_id': turn_id, 'create_time': now,
           'content_item_kinds': ['assistant.text'], 'content_item_metadata': [{'provenance': {'type': 'assistant'}}]}}
    payload = {'message': '', 'replacement_history': [msg], 'retained_context': {'verified_answers': [], 'incomplete': False,
               'user_messages': [], 'user_messages_incomplete': False, 'assistant_messages': [{'revision': 'retained_local_' + uuid.uuid4().hex,
               'order': 1, 'turn_id': turn_id, 'message_id': mid, 'text': summary, 'complete': True}]}}
    meta = dict(meta, ordinal=0)
    events = [meta, {'timestamp': stamp, 'ordinal': 1, 'type': 'compacted', 'payload': payload},
              {'timestamp': stamp, 'ordinal': 2, 'type': 'event_msg', 'payload': {'type': 'item_completed', 'thread_id': tid,
              'turn_id': turn_id, 'item': {'type': 'ContextCompaction', 'id': cid}, 'started_at_ms': ms, 'completed_at_ms': ms}}]
    raw = [(json.dumps(e, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8') for e in events]
    return b''.join(raw), len(raw[0]), turn_id, mid, cid


def write_live(path, content):
    temp = path.with_name(path.name + '.local-compact-' + uuid.uuid4().hex)
    try:
        with temp.open('xb') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.replace(temp, path)
        except PermissionError:
            # Windows app may retain a file handle after archive. Caller must verify unloading first.
            with path.open('r+b') as f:
                f.seek(0)
                f.write(content)
                f.truncate()
                f.flush()
                os.fsync(f.fileno())
    finally:
        if temp.exists():
            temp.unlink()


def compact(home, tid, summary_path, out, apply=False):
    if tid in {os.environ.get('CODEX_THREAD_ID'), os.environ.get('CODEX_SESSION_ID')}:
        raise ValueError('Refusing to rewrite the executing thread; use a separate authorized thread.')
    row = thread(home, tid)
    if row['archived'] != 1:
        raise ValueError('Archive the idle target through the app before compaction; cached threads are unsafe.')
    validate_schema(home)
    path = Path(row['rollout_path'])
    original_hash, original_size = digest(path), path.stat().st_size
    with path.open(encoding='utf-8') as f:
        meta = json.loads(next(f))
    if meta.get('type') != 'session_meta' or meta.get('payload', {}).get('id') != tid:
        raise ValueError('Session metadata does not match target UUID.')
    summary = Path(summary_path).read_text(encoding='utf-8-sig').strip()
    if not summary or len(summary.encode('utf-8')) > 96000:
        raise ValueError('Summary must be nonempty and under 96 KB; review task coverage before applying.')
    now = time.time()
    preview, *_ = checkpoint(meta, tid, summary, now)
    plan = {'thread_id': tid, 'original_bytes': original_size, 'checkpoint_estimated_bytes': len(preview),
            'original_sha256': original_hash, 'summary_file': str(Path(summary_path).resolve()), 'applied': False}
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if not apply:
        dump(out / 'plan.json', plan)
        return plan
    backup = out / ('backup-' + dt.datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:6])
    backup.mkdir()
    plan['backup_dir'] = str(backup.resolve())
    dump(backup / 'manifest.json', plan | {'status': 'backing_up'})
    for name in DBS:
        source = connect(home, name, True)
        target = sqlite3.connect(backup / name)
        try:
            source.backup(target, pages=4096, sleep=.01)
            if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise ValueError('Invalid database backup: ' + name)
        finally:
            target.close()
            source.close()
    original = backup / (tid + '.original.jsonl')
    shutil.copy2(path, original)
    if digest(original) != original_hash or digest(path) != original_hash:
        raise ValueError('Target changed while backing up. No compaction applied.')
    dump(backup / 'thread-state.json', row)
    shutil.copy2(summary_path, backup / 'summary.md')
    summary += '\n\n完整旧记录离线备份：' + str(original.resolve()) + '。旧错误回合不是当前任务。'
    content, offset, turn_id, mid, cid = checkpoint(meta, tid, summary, now)
    ms = int(now * 1000)
    con = connect(home, DBS[1])
    con.execute('ATTACH DATABASE ? AS statedb', (str((Path(home) / DBS[0]).resolve()),))
    touched = False
    committed = False
    try:
        con.execute('BEGIN IMMEDIATE')
        live = dict(con.execute('SELECT * FROM statedb.threads WHERE id=?', (tid,)).fetchone())
        # Compare full state row as well as bytes to detect activity after archive.
        if live != row or digest(path) != original_hash:
            raise ValueError('Concurrent thread modification detected; retry inspection.')
        touched = True
        write_live(path, content)
        for table in TABLES:
            con.execute('DELETE FROM ' + table + ' WHERE thread_id=?', (tid,))
        con.execute('INSERT INTO thread_turns(thread_id,turn_id,rollout_ordinal,status,started_at,completed_at,duration_ms,final_agent_item_id,rollout_byte_offset,rollout_end_ordinal,rollout_end_byte_offset,root_turn_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (tid, turn_id, 1, 'completed', int(now), int(now), 0, mid, offset, 2, len(content), turn_id))
        for ordinal, item in [(1, {'type': 'agentMessage', 'id': mid, 'text': summary, 'phase': 'final_answer'}), (2, {'type': 'contextCompaction', 'id': cid})]:
            con.execute('INSERT INTO thread_items(thread_id,turn_id,item_id,rollout_ordinal,created_at_ms,item_json,item_type,updated_at_ordinal,started_at_ms,completed_at_ms) VALUES(?,?,?,?,?,?,?,?,?,?)',
                        (tid, turn_id, item['id'], ordinal, ms, json.dumps(item, ensure_ascii=False), item['type'], ordinal, ms, ms))
        con.execute('INSERT INTO thread_history_projection_state(thread_id,next_rollout_byte_offset,next_rollout_ordinal,items_revision,items_revision_byte_offset) VALUES(?,?,?,?,?) ON CONFLICT(thread_id) DO UPDATE SET next_rollout_byte_offset=excluded.next_rollout_byte_offset,next_rollout_ordinal=excluded.next_rollout_ordinal,items_revision=excluded.items_revision,items_revision_byte_offset=excluded.items_revision_byte_offset',
                    (tid, len(content), 3, uuid.uuid4().hex.upper(), len(content)))
        con.execute('UPDATE statedb.threads SET tokens_used=0,updated_at=?,updated_at_ms=? WHERE id=?', (int(now), ms, tid))
        if digest(path) != hashlib.sha256(content).hexdigest():
            raise ValueError('Written checkpoint hash mismatch.')
        con.commit()
        committed = True
    except Exception as exc:
        con.rollback()
        if touched:
            try:
                write_live(path, original.read_bytes())
            except Exception as restore_error:
                dump(backup / 'manifest.json', plan | {'status': 'restore_failed', 'error': str(exc), 'restore_error': str(restore_error)})
                raise RuntimeError('Restore failed; preserve backup at ' + str(backup)) from restore_error
        dump(backup / 'manifest.json', plan | {'status': 'rolled_back', 'error': str(exc)})
        raise
    finally:
        con.close()
    plan.update(applied=committed, compressed_bytes=len(content), compressed_sha256=digest(path), checkpoint_turn_id=turn_id,
                status='local_compaction_complete', model_reply_test='pending')
    dump(backup / 'manifest.json', plan)
    dump(out / 'result.json', plan)
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['inspect', 'compact'])
    parser.add_argument('--home', type=Path, default=Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex'))
    parser.add_argument('--thread', required=True)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--summary', type=Path)
    parser.add_argument('--apply', action='store_true')
    a = parser.parse_args()
    if a.action == 'compact' and not a.summary:
        parser.error('compact requires --summary')
    try:
        value = inspect(a.home, a.thread, a.out) if a.action == 'inspect' else compact(a.home, a.thread, a.summary, a.out, a.apply)
        print(json.dumps(value, ensure_ascii=False, indent=2))
    except Exception as exc:
        parser.exit(1, 'Stopped: ' + str(exc) + '\n')


if __name__ == '__main__':
    main()
