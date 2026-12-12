-- 004: WhatsApp Cloud API channel.
--   chat_sessions.wa_id   the patient's WhatsApp number (digits, e.g. 923001234567): one chat per number
--   wa_inbound            WhatsApp message ids already handled (Meta retries webhooks; a message is answered once)
--   wa_outbox             every message the clinic sends to WhatsApp (AI reply, staff reply, appointment update).
--                         Written in the same transaction as the chat message, sent afterwards, retried on failure.

alter table chat_sessions add column if not exists wa_id text;
create unique index if not exists chat_sessions_wa_id_key on chat_sessions (wa_id) where wa_id is not null;

create table if not exists wa_inbound (
  message_id  text primary key,
  wa_id       text not null,
  received_at timestamptz not null default now()
);
alter table wa_inbound enable row level security;

create table if not exists wa_outbox (
  id              uuid primary key default gen_random_uuid(),
  session_id      uuid references chat_sessions(id) on delete cascade,
  wa_id           text not null,
  body            text not null,
  source          text not null default 'ai' check (source in ('ai','staff','system')),
  status          text not null default 'pending' check (status in ('pending','sending','sent','failed')),
  attempts        integer not null default 0,
  error           text,
  wa_message_id   text,
  created_at      timestamptz not null default now(),
  next_attempt_at timestamptz not null default now(),
  claimed_at      timestamptz,
  sent_at         timestamptz
);
create index if not exists wa_outbox_due_idx on wa_outbox (status, next_attempt_at);
create index if not exists wa_outbox_session_idx on wa_outbox (session_id, created_at);
alter table wa_outbox enable row level security;
