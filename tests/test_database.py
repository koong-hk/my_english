"""Run PostgreSQL migrations without opening network or Unix sockets."""
import subprocess
from pathlib import Path

import pytest

pgserver = pytest.importorskip('pgserver')


@pytest.fixture(scope='module')
def database(tmp_path_factory):
    binaries = Path(pgserver.__file__).parent / 'pginstall' / 'bin'
    data = tmp_path_factory.mktemp('postgres')
    subprocess.run([str(binaries / 'initdb'), '-D', str(data), '-A', 'trust'],
                   check=True, capture_output=True)

    def execute(sql):
        # -j accepts a whole SQL command until a blank line. Keep function bodies intact.
        sql = '\n'.join(line for line in sql.splitlines() if line.strip()) + '\n\n'
        result = subprocess.run([str(binaries / 'postgres'), '--single', '-j', '-D', str(data), 'postgres'],
                                input=sql, text=True, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr
        assert 'ERROR:' not in result.stderr and 'FATAL:' not in result.stderr, result.stderr
        return result.stdout

    execute('''CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role;
        CREATE TABLE english_lessons(study_date date primary key);
        CREATE TABLE english_submissions(id text primary key,study_date date not null references english_lessons(study_date),draft text,profile_id text);
        CREATE TABLE english_jobs(key text primary key,status text,updated_at timestamptz default now());
        INSERT INTO english_lessons VALUES ('2026-01-01');
        INSERT INTO english_submissions VALUES ('old','2026-01-01','keep','father');''')
    migration = (Path(__file__).parents[1] / 'migrations/001_persistence_and_usage.sql').read_text()
    execute(migration)
    execute(migration)
    return execute


def test_migration_preserves_records_and_allows_missing_lesson(database):
    database('''INSERT INTO english_submissions VALUES ('orphan','2026-01-02','answer','guest');
        DO $$ BEGIN
        ASSERT (SELECT draft FROM english_submissions WHERE id='old')='keep';
        ASSERT (SELECT count(*) FROM english_submissions)=2;
        END $$;''')


def test_budget_reservation_daily_limit_and_recorded_usage(database):
    database('''TRUNCATE english_api_usage;
        SELECT reserve_english_api('a','gpt-4o-mini',null,30,0.05,0.05);
        DO $$ DECLARE blocked boolean:=false; BEGIN
        BEGIN PERFORM reserve_english_api('b','gpt-4o-mini',null,30,0.05,0.05);
        EXCEPTION WHEN raise_exception THEN blocked:=true; END;
        ASSERT blocked;
        END $$;
        SELECT finish_english_api('a','received',1000,1000);
        DO $$ DECLARE summary jsonb; blocked boolean:=false; BEGIN
        summary:=english_usage_summary();
        ASSERT (summary->>'cost')::numeric=0.00075;
        ASSERT (summary->>'calls_today')::integer=1;
        BEGIN PERFORM reserve_english_api('c','gpt-4o-mini',null,1,5,0.05);
        EXCEPTION WHEN raise_exception THEN blocked:=true; END;
        ASSERT blocked;
        END $$;''')


def test_stale_job_recovery_and_uncertain_billing(database):
    database('''TRUNCATE english_api_usage,english_jobs;
        INSERT INTO english_jobs VALUES ('job','processing',now()-interval '11 minutes',null);
        DO $$ BEGIN ASSERT claim_english_job('job'); END $$;
        UPDATE english_jobs SET updated_at=now()-interval '11 minutes';
        SELECT reserve_english_api('pending','gpt-4o-mini','job',30,5,0.05);
        DO $$ BEGIN ASSERT NOT claim_english_job('job'); END $$;
        SELECT finish_english_api('pending','uncertain',0,0);
        DO $$ BEGIN
        ASSERT NOT claim_english_job('job');
        ASSERT (english_usage_summary()->>'cost')::numeric=0.05;
        END $$;
        SELECT finish_english_api('pending','received',100,100);
        UPDATE english_jobs SET result='{"saved":"response"}';
        DO $$ BEGIN
        ASSERT claim_english_job('job');
        ASSERT (SELECT result FROM english_jobs)='{"saved":"response"}'::jsonb;
        END $$;''')


def test_grammar_revision_and_account_separation(database):
    database('''DO $$ BEGIN
        ASSERT save_english_grammar('father','g','title','first',0);
        ASSERT save_english_grammar('father','g','title','second',1);
        ASSERT NOT save_english_grammar('father','g','title','stale',1);
        ASSERT save_english_grammar('son','g','title','son',0);
        ASSERT (SELECT data->>'body' FROM english_app_records WHERE profile_id='father' AND record_key='g')='second';
        ASSERT (SELECT data->>'body' FROM english_app_records WHERE profile_id='son' AND record_key='g')='son';
        END $$;''')
