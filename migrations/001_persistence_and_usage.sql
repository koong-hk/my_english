-- Run once in Supabase SQL Editor. Safe to rerun, existing records are retained.
begin;
-- A learner answer can exist before the daily lesson is generated.
do $$
declare item record;
begin
 for item in select c.conname from pg_constraint c
 where c.conrelid='public.english_submissions'::regclass and c.contype='f'
 and c.confrelid='public.english_lessons'::regclass
 loop
 execute format('alter table public.english_submissions drop constraint %I',item.conname);
 end loop;
end; $$;
alter table public.english_jobs add column if not exists result jsonb;

create table if not exists public.english_app_records (
 profile_id text not null check (profile_id in ('guest','father','son')),
 kind text not null,
 record_key text not null,
 data jsonb not null,
 updated_at timestamptz not null default now(),
 primary key(profile_id,kind,record_key)
);
alter table public.english_app_records enable row level security;
create table if not exists public.english_api_usage (
 id text primary key,
 created_at timestamptz not null default now(),
 model text not null,
 job_key text,
 status text not null default 'pending',
 prompt_tokens bigint not null default 0,
 completion_tokens bigint not null default 0,
 cost_usd numeric not null default 0,
 reserved_usd numeric not null
);
alter table public.english_api_usage enable row level security;
create index if not exists english_api_usage_created on public.english_api_usage(created_at);
create index if not exists english_api_usage_job on public.english_api_usage(job_key);

create or replace function public.english_usage_summary()
returns jsonb language sql security invoker set search_path=public as $$
 select jsonb_build_object(
 'calls_today',count(*) filter(where (created_at at time zone 'Asia/Seoul')::date=(now() at time zone 'Asia/Seoul')::date),
 'calls',count(*) filter(where date_trunc('month',created_at at time zone 'Asia/Seoul')=date_trunc('month',now() at time zone 'Asia/Seoul')),
 'cost',coalesce(sum(case when status in ('pending','uncertain','connection_uncertain','failed','api_error') then greatest(cost_usd,reserved_usd) else cost_usd end)
 filter(where date_trunc('month',created_at at time zone 'Asia/Seoul')=date_trunc('month',now() at time zone 'Asia/Seoul')),0),
 'input_tokens',coalesce(sum(prompt_tokens) filter(where date_trunc('month',created_at at time zone 'Asia/Seoul')=date_trunc('month',now() at time zone 'Asia/Seoul')),0),
 'output_tokens',coalesce(sum(completion_tokens) filter(where date_trunc('month',created_at at time zone 'Asia/Seoul')=date_trunc('month',now() at time zone 'Asia/Seoul')),0))
 from english_api_usage;
$$;

create or replace function public.reserve_english_api(attempt_id text, model_name text, job_key text,
 daily_limit integer, monthly_budget numeric, reserved_cost numeric)
returns void language plpgsql security invoker set search_path=public as $$
declare usage jsonb;
begin
 if daily_limit<1 or monthly_budget<=0 or reserved_cost<=0 then raise exception 'Invalid API limits'; end if;
 -- A single lock serializes reservations across all accounts and runners.
 perform pg_advisory_xact_lock(71042026);
 if exists(select 1 from english_api_usage where id=attempt_id) then return; end if;
 usage:=english_usage_summary();
 if (usage->>'calls_today')::integer>=daily_limit then raise exception 'Daily API limit reached'; end if;
 if (usage->>'cost')::numeric+reserved_cost>monthly_budget then raise exception 'Monthly API budget reached'; end if;
 insert into english_api_usage(id,model,job_key,reserved_usd) values(attempt_id,model_name,job_key,reserved_cost);
end; $$;

create or replace function public.finish_english_api(attempt_id text, attempt_status text,
 input_tokens bigint, output_tokens bigint)
returns void language plpgsql security invoker set search_path=public as $$
declare price_in numeric; price_out numeric; item public.english_api_usage;
begin
 select * into item from english_api_usage where id=attempt_id for update;
 if not found then raise exception 'Unknown API attempt'; end if;
 if item.model='gpt-4o-mini' then price_in:=0.15; price_out:=0.60;
 elsif item.model='gpt-4o' then price_in:=2.50; price_out:=10.00;
 else
 -- Unknown model pricing keeps its reservation until reconciled.
 update english_api_usage set status='uncertain',prompt_tokens=greatest(input_tokens,0),
 completion_tokens=greatest(output_tokens,0) where id=attempt_id;
 return;
 end if;
 update english_api_usage set status=attempt_status,
 prompt_tokens=greatest(input_tokens,0),completion_tokens=greatest(output_tokens,0),
 cost_usd=(greatest(input_tokens,0)*price_in+greatest(output_tokens,0)*price_out)/1000000
 where id=attempt_id;
end; $$;

create or replace function public.claim_english_job(job_key text)
returns boolean language plpgsql security invoker set search_path=public as $$
declare claimed text;
begin
 insert into english_jobs(key,status) values(job_key,'processing')
 on conflict(key) do update set status='processing',updated_at=now()
 where (english_jobs.status='failed' or
       (english_jobs.status='processing' and english_jobs.updated_at<now()-interval '10 minutes'))
 and not exists(select 1 from english_api_usage u where u.job_key=english_jobs.key
                and u.status in ('pending','uncertain','connection_uncertain'))
 returning key into claimed;
 return claimed is not null;
end; $$;

create or replace function public.save_english_grammar(profile text, lesson_id text, title text, body text,
 expected_revision integer)
returns boolean language plpgsql security invoker set search_path=public as $$
declare changed integer;
begin
 if profile not in ('guest','father','son') or length(trim(title))=0 or length(trim(body))=0 then
 raise exception 'Invalid grammar record'; end if;
 if expected_revision=0 then
 insert into english_app_records(profile_id,kind,record_key,data) values(profile,'grammar',lesson_id,
 jsonb_build_object('id',lesson_id,'title',title,'body',body,'revision',1)) on conflict do nothing;
 else
 update english_app_records set data=jsonb_build_object('id',lesson_id,'title',title,'body',body,
 'revision',expected_revision+1),updated_at=now()
 where profile_id=profile and kind='grammar' and record_key=lesson_id
 and (data->>'revision')::integer=expected_revision;
 end if;
 get diagnostics changed=row_count;
 return changed=1;
end; $$;

grant all on public.english_app_records,public.english_api_usage to service_role;
revoke all on function public.english_usage_summary() from public,anon,authenticated;
revoke all on function public.reserve_english_api(text,text,text,integer,numeric,numeric) from public,anon,authenticated;
revoke all on function public.finish_english_api(text,text,bigint,bigint) from public,anon,authenticated;
revoke all on function public.save_english_grammar(text,text,text,text,integer) from public,anon,authenticated;
grant execute on function public.english_usage_summary() to service_role;
grant execute on function public.reserve_english_api(text,text,text,integer,numeric,numeric) to service_role;
grant execute on function public.finish_english_api(text,text,bigint,bigint) to service_role;
grant execute on function public.save_english_grammar(text,text,text,text,integer) to service_role;
commit;
