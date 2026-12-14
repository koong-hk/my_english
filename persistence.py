"""Account-scoped durable records and one-time import of existing local data."""
import json
from datetime import datetime

from daily_service import DailyService


class CloudStore:
    def __init__(self, config, profile):
        self.service = DailyService(config)
        self.profile = profile

    def get(self, kind, key):
        rows = self.service.rows('english_app_records', profile_id='eq.' + self.profile,
                                 kind='eq.' + kind, record_key='eq.' + str(key))
        return rows[0]['data'] if rows else None

    def list(self, kind, limit=100):
        return [row['data'] for row in self.service.rows(
            'english_app_records', profile_id='eq.' + self.profile, kind='eq.' + kind,
            order='updated_at.desc,record_key.asc', limit=str(limit))]

    def put(self, kind, key, data, ignore_duplicates=False):
        self.service.request('POST', 'english_app_records', {
            'profile_id': self.profile, 'kind': kind, 'record_key': str(key), 'data': data,
            'updated_at': datetime.now().astimezone().isoformat(),
        }, {'on_conflict': 'profile_id,kind,record_key'}, ignore_duplicates=ignore_duplicates)

    def delete(self, kind, key):
        self.service.request('DELETE', 'english_app_records', params={
            'profile_id': 'eq.' + self.profile, 'kind': 'eq.' + kind,
            'record_key': 'eq.' + str(key)})

    def save_grammar(self, key, title, body, revision):
        return self.service.request('POST', 'rpc/save_english_grammar', {
            'profile': self.profile, 'lesson_id': key, 'title': title, 'body': body,
            'expected_revision': revision})

    def migrate(self, conn):
        if self.get('migration', 'sqlite-v1'):
            return
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'study_history' in tables:
            for row in conn.execute('SELECT * FROM study_history'):
                row = dict(row)
                key = row.get('cache_key') or 'legacy-' + str(row['id'])
                row.update(id=key, cache_key=key)
                self.put('study', key, row, ignore_duplicates=True)
        if 'writing_drafts' in tables:
            for row in conn.execute('SELECT * FROM writing_drafts'):
                self.put('draft', row['cache_key'], {'draft': row['draft']}, ignore_duplicates=True)
        if 'api_usage' in tables:
            for row in conn.execute('SELECT * FROM api_usage'):
                row = dict(row)
                # Legacy timestamps were recorded in the server's local timezone.
                created = datetime.fromisoformat(row['created_at']).astimezone().isoformat()
                self.service.request('POST', 'english_api_usage', {
                    'id': 'legacy-' + self.profile + '-' + str(row['id']),
                    'created_at': created, 'model': row['model'], 'status': row['status'],
                    'prompt_tokens': row['prompt_tokens'], 'completion_tokens': row['completion_tokens'],
                    'cost_usd': row['cost_usd'], 'reserved_usd': 0.05,
                }, {'on_conflict': 'id'}, ignore_duplicates=True)
        if 'grammar_lessons' in tables:
            for row in conn.execute('SELECT * FROM grammar_lessons'):
                self.put('grammar', row['id'], dict(row), ignore_duplicates=True)
        self.put('migration', 'sqlite-v1', {'completed': True})
