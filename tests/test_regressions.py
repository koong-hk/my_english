import ast
import copy
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from daily_service import DailyService, Feedback
from persistence import CloudStore


class MemoryService(DailyService):
    def __init__(self):
        self.tables = {'english_submissions': [], 'english_lessons': [],
                       'english_jobs': [], 'english_app_records': [], 'english_api_usage': []}
        self.model = Mock(return_value={'assessment': '좋아요', 'corrected': 'Hello',
                                        'explanation': '설명', 'suggestions': []})
        self.config = {}

    def rows(self, table, **params):
        rows = self.tables[table]
        for name, value in params.items():
            if str(value).startswith('eq.'):
                rows = [r for r in rows if str(r.get(name)) == value[3:]]
        return copy.deepcopy(rows)

    def request(self, method, path, data=None, params=None, ignore_duplicates=False):
        if method == 'POST' and path == 'rpc/claim_english_job':
            key = data['job_key']
            existing = next((r for r in self.tables['english_jobs'] if r['key'] == key), None)
            if existing and existing['status'] == 'processing':
                return False
            if existing:
                existing['status'] = 'processing'
            else:
                self.tables['english_jobs'].append({'key': key, 'status': 'processing'})
            return True
        table = self.tables[path]
        if method == 'GET':
            return self.rows(path, **(params or {}))
        if method == 'POST':
            keys = (params or {}).get('on_conflict', 'id').split(',')
            match = next((r for r in table if all(r.get(k) == data.get(k) for k in keys)), None)
            if match is None:
                table.append(copy.deepcopy(data))
                return [copy.deepcopy(data)]
            if not ignore_duplicates:
                match.update(copy.deepcopy(data))
            return [copy.deepcopy(match)]
        matches = self.rows(path, **(params or {}))
        for row in table:
            if row in matches:
                row.update(copy.deepcopy(data or {}))
        return self.rows(path, **(params or {}))


def test_missing_lesson_saves_before_feedback_and_is_idempotent():
    service = MemoryService()
    first = service.submit('2026-12-14', 'My answer', 'guest')
    second = service.submit('2026-12-14', 'My answer', 'guest')
    assert first == second
    assert len(service.tables['english_submissions']) == 1
    service.model.assert_not_called()
    assert not service.tables['english_jobs']
    service.tables['english_lessons'].append({'study_date': '2026-12-14', 'korean': '질문',
                                             'natural_expression': 'My answer'})
    assert service.submit('2026-12-14', 'My answer', 'guest')['feedback']['corrected'] == 'Hello'
    assert service.submit('2026-12-14', 'My answer', 'guest')['feedback']['corrected'] == 'Hello'
    service.model.assert_called_once()


def test_accounts_do_not_share_submission_ids():
    service = MemoryService()
    assert service.submit('2026-12-14', 'Hello', 'father')['id'] != service.submit('2026-12-14', 'Hello', 'son')['id']
    assert len(service.tables['english_submissions']) == 2


def test_feedback_checkpoint_avoids_another_api_call():
    service = MemoryService()
    checkpoint = {'assessment': '좋아요', 'corrected': 'Hello', 'explanation': '설명', 'suggestions': []}
    service.tables['english_jobs'].append({'key': 'feedback:retry', 'result': checkpoint})
    assert DailyService.model(service, Feedback, 'system', {}, 'feedback:retry') == checkpoint


def test_cloud_import_does_not_overwrite_newer_records_or_resurrect_deleted_records(tmp_path):
    conn = sqlite3.connect(tmp_path / 'old.db')
    conn.row_factory = sqlite3.Row
    conn.execute('CREATE TABLE study_history(id integer, created_at text,korean_input text,result_json text,cache_key text)')
    conn.execute('INSERT INTO study_history VALUES (1,?,?,?,?)', ('2026-12-01 12:00:00', '문장', '{}', 'cache'))
    conn.execute('CREATE TABLE grammar_lessons(id text,title text,body text,revision integer)')
    conn.execute("INSERT INTO grammar_lessons VALUES ('g','old','old',1)")
    service = MemoryService()
    store = object.__new__(CloudStore)
    store.service, store.profile = service, 'father'
    store.put('grammar', 'g', {'id': 'g', 'body': 'new', 'revision': 3})
    store.migrate(conn)
    assert store.get('study', 'cache')['korean_input'] == '문장'
    assert store.get('grammar', 'g')['revision'] == 3
    service.tables['english_app_records'] = [r for r in service.tables['english_app_records'] if r['kind'] != 'study']
    store.migrate(conn)
    assert store.get('study', 'cache') is None
    other_process = object.__new__(CloudStore)
    other_process.service, other_process.profile = service, 'father'
    assert other_process.get('grammar', 'g')['body'] == 'new'
    other_process.profile = 'son'
    assert other_process.get('grammar', 'g') is None


def main_functions():
    path = Path(__file__).parents[1] / 'my_english_app_v5_2.py'
    names = {'contains_hangul', 'normalize_result', 'validate_english_result', 'generate_english', 'make_cache_key'}
    tree = ast.parse(path.read_text())
    namespace = {'re': re, 'hashlib': hashlib}
    exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names],
                            type_ignores=[]), str(path), 'exec'), namespace)
    return namespace


def valid_result():
    value = {k: 'Hello there' for k in ('natural_translation', 'polite_spoken', 'written', 'pattern')}
    value.update({k: '한국어 설명' for k in ('natural_korean', 'polite_korean', 'written_korean', 'pattern_meaning', 'pattern_explanation')})
    value.update(examples=[{'english': 'Hello', 'korean': '안녕'} for _ in range(5)], grammar_notes=['문법 설명'] * 4)
    return value


@pytest.mark.parametrize('count', [0, 3, 7])
def test_empty_or_invalid_grammar_rejected(count):
    ns = main_functions()
    result = valid_result()
    result['grammar_notes'] = [''] * count
    with pytest.raises(ValueError):
        ns['validate_english_result'](result)


@pytest.mark.parametrize('count', [4, 6])
def test_exactly_five_examples(count):
    result = valid_result()
    result['examples'] = [{'english': 'Hello', 'korean': '안녕'}] * count
    with pytest.raises(ValueError):
        main_functions()['validate_english_result'](result)


def test_valid_cache_bypasses_cloud_claim_and_paid_generation():
    ns = main_functions()
    cloud = SimpleNamespace(service=Mock())
    result = valid_result()
    ns.update(CLOUD_STORE=cloud, FAMILY_ACCOUNT='guest', get_cached_result=lambda key: result)
    assert ns['generate_english']('문장', '일상') == (result, True, 0.0)
    cloud.service.claim.assert_not_called()


def test_main_form_keeps_cloud_draft_when_translation_fails(monkeypatch, tmp_path):
    import shutil
    import persistence
    from streamlit.testing.v1 import AppTest
    service = MemoryService()
    monkeypatch.setattr(persistence, 'DailyService', lambda config: service)
    monkeypatch.setenv('SUPABASE_URL', 'https://example.invalid')
    monkeypatch.setenv('SUPABASE_SECRET_KEY', 'test-only')
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    root = Path(__file__).parents[1]
    for source in root.glob('*.py'):
        shutil.copy(source, tmp_path / source.name)
    shutil.copy(root / 'grammar_modal_perfect.md', tmp_path / 'grammar_modal_perfect.md')
    app = AppTest.from_file(str(tmp_path / 'my_english_app_v5_2.py')).run()
    assert not app.exception
    app.text_area[0].input('일정 확인 후 알려줄게')
    app.text_area[1].input('I will check and let you know.')
    next(button for button in app.button if button.label == '✨ 자연스러운 영어 문장 만들기').click()
    app.run()
    assert not app.exception
    drafts = [row for row in service.tables['english_app_records'] if row['kind'] == 'draft']
    assert len(drafts) == 1
    assert drafts[0]['data']['draft'] == 'I will check and let you know.'
    # A fresh Streamlit session reads the answer from durable storage.
    restarted = AppTest.from_file(str(tmp_path / 'my_english_app_v5_2.py')).run()
    next(radio for radio in restarted.radio if radio.label == '메뉴').set_value('나의 학습장')
    restarted.run()
    assert not restarted.exception
    assert any('I will check and let you know.' in item.value for item in restarted.markdown)
