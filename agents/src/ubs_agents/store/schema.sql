-- UBS Greenfield Sim: run database (Postgres / Supabase). Applied by `ubs-agents db init`.

create table if not exists runs (
    id text primary key,
    scenario text not null,
    seed integer not null,
    status text not null,
    max_usd double precision not null,
    spent_usd double precision not null,
    target_rounds integer not null,
    start_round integer not null,
    last_completed_round integer,
    log_language text not null,
    config jsonb not null,
    note text,
    created_at timestamptz not null,
    updated_at timestamptz not null
);

create table if not exists rounds (
    run_id text not null references runs (id) on delete cascade,
    round integer not null,
    mode text not null,
    mode_reason text not null,
    cost_usd double precision not null,
    input_tokens bigint not null,
    output_tokens bigint not null,
    web_search_requests integer not null,
    notebook jsonb not null,
    reserve_eur double precision,
    free_after_reserve_eur double precision,
    state_after jsonb,
    started_at timestamptz not null,
    finished_at timestamptz not null,
    primary key (run_id, round)
);
-- Added after the first runs: the reserve and the free budget after it, per round.
alter table rounds add column if not exists reserve_eur double precision;
alter table rounds add column if not exists free_after_reserve_eur double precision;

create table if not exists round_reports (
    run_id text not null references runs (id) on delete cascade,
    round integer not null,
    report jsonb not null,
    primary key (run_id, round)
);

create table if not exists messages (
    id bigserial primary key,
    run_id text not null references runs (id) on delete cascade,
    round integer not null,
    stage text not null,
    agent_id text not null,
    role text not null,
    attempt integer not null,
    model text not null,
    content jsonb not null,
    input_tokens integer not null,
    output_tokens integer not null,
    cache_write_tokens integer not null,
    cache_read_tokens integer not null,
    web_search_requests integer not null,
    web_fetch_requests integer not null,
    cost_usd double precision not null,
    created_at timestamptz not null
);
create index if not exists messages_run_round on messages (run_id, round);

create table if not exists decisions (
    id bigserial primary key,
    run_id text not null references runs (id) on delete cascade,
    round integer not null,
    seq integer not null,
    action text,
    payload jsonb not null,
    proposed_by jsonb not null,
    status text not null,
    reason text not null
);
create index if not exists decisions_run_round on decisions (run_id, round);

create table if not exists log_entries (
    id bigserial primary key,
    run_id text not null references runs (id) on delete cascade,
    round integer not null,
    section text not null,
    language text not null,
    content text not null
);
create index if not exists log_entries_run_round on log_entries (run_id, round);

create table if not exists sources (
    id bigserial primary key,
    run_id text not null references runs (id) on delete cascade,
    round integer not null,
    agent_id text not null,
    url text not null,
    title text,
    kind text not null,
    used_for text
);
create index if not exists sources_run on sources (run_id);

-- The structured decision log, one row per round (ubs_agents.decision_log).
create table if not exists decision_log (
    run_id text not null references runs (id) on delete cascade,
    round integer not null,
    data jsonb not null,
    created_at timestamptz not null,
    primary key (run_id, round)
);
