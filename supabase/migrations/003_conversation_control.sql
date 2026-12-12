-- 003: AI / human conversation control (local demo; WhatsApp later reuses the same tables).
--   mode:  ai_auto   = the AI answers every message
--          human_only = the AI never answers; staff reply by hand            (default for registered patients)
--          ai_paused  = the AI is silent for now (optionally until paused_until), staff handle it
--          shared     = the AI answers, staff can also write; the AI stays quiet once staff have replied to a message
--   Global switch: clinic_settings.ai_global_enabled = false silences the AI everywhere without touching these modes.

alter table chat_sessions
  add column if not exists contact_name    text,
  add column if not exists contact_phone   text,
  add column if not exists is_registered   boolean not null default false,   -- phone matched an existing patient when identified
  add column if not exists mode            text not null default 'ai_auto',
  add column if not exists mode_source     text not null default 'default',  -- 'default' (automatic) or 'staff' (chosen by staff)
  add column if not exists paused_until    timestamptz,
  add column if not exists assigned_to     text,
  add column if not exists assigned_at     timestamptz,
  add column if not exists last_message_at timestamptz,
  add column if not exists staff_read_seq  bigint not null default 0;       -- patient messages up to this seq were seen by staff

do $$ begin
  if not exists (select 1 from pg_constraint where conname = 'chat_sessions_mode_check') then
    alter table chat_sessions add constraint chat_sessions_mode_check
      check (mode in ('ai_auto','human_only','ai_paused','shared'));
  end if;
  if not exists (select 1 from pg_constraint where conname = 'chat_sessions_mode_source_check') then
    alter table chat_sessions add constraint chat_sessions_mode_source_check check (mode_source in ('default','staff'));
  end if;
end $$;

update chat_sessions s set last_message_at = (select max(m.created_at) from chat_messages m where m.session_id = s.id)
  where last_message_at is null;
create index if not exists chat_sessions_inbox_idx on chat_sessions (last_message_at desc) where last_message_at is not null;

-- staff can write into a conversation
alter table chat_messages drop constraint if exists chat_messages_role_check;
alter table chat_messages add constraint chat_messages_role_check check (role in ('user','assistant','system','staff'));
alter table chat_messages add column if not exists sender text;              -- staff member name for role = 'staff'

-- people conversations can be assigned to
create table if not exists staff_members (
  id         uuid primary key default gen_random_uuid(),
  name       text not null unique,
  is_active  boolean not null default true,
  created_at timestamptz not null default now()
);
alter table staff_members enable row level security;
insert into staff_members (name) values ('Doctor'), ('Receptionist') on conflict (name) do nothing;

-- audit trail: who changed a mode / took over / assigned
create table if not exists conversation_events (
  id         uuid primary key default gen_random_uuid(),
  session_id uuid not null references chat_sessions(id) on delete cascade,
  actor      text not null,
  action     text not null,
  detail     jsonb,
  created_at timestamptz not null default now()
);
create index if not exists conversation_events_session_idx on conversation_events (session_id, created_at);
alter table conversation_events enable row level security;

insert into clinic_settings (key, value, is_confirmed, note)
  values ('ai_global_enabled', 'true'::jsonb, true, 'Master AI switch. false = the AI answers nobody; conversation modes are kept.')
  on conflict (key) do nothing;
