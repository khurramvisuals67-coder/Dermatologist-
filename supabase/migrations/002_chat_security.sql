-- 002: private chat sessions (secret token), session expiry, ordered messages for polling, appointment<->chat link.
alter table chat_sessions add column if not exists token_hash text;                 -- sha256 of the secret held only by the patient's browser
alter table chat_sessions add column if not exists last_active_at timestamptz not null default now();
create index if not exists chat_sessions_last_active_idx on chat_sessions (last_active_at);

-- strictly increasing cursor so the chat page can poll "messages after N" (staff updates arrive as new messages)
alter table chat_messages add column if not exists seq bigint generated always as identity;
create index if not exists chat_messages_session_seq_idx on chat_messages (session_id, seq);

-- appointments created from a chat remember which chat to notify when the clinic approves / moves / cancels them
do $$ begin
  if not exists (select 1 from pg_constraint where conname = 'appointments_chat_session_fk') then
    alter table appointments add constraint appointments_chat_session_fk
      foreign key (chat_session_id) references chat_sessions(id) on delete set null;
  end if;
end $$;
create index if not exists appointments_chat_session_idx on appointments (chat_session_id) where chat_session_id is not null;
