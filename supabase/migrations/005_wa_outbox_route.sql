-- 005: every queued WhatsApp message belongs to ONE sender ("route" = provider + gateway/number). A backend only sends its
-- own route, so a test backend or a second deployment sharing this database can never send through another's number.
-- New rows use status 'queued' (older code only picks up 'pending', so it cannot take them during an upgrade).
alter table wa_outbox add column if not exists route text;
alter table wa_outbox drop constraint if exists wa_outbox_status_check;
alter table wa_outbox add constraint wa_outbox_status_check check (status in ('queued','pending','sending','sent','failed'));
create index if not exists wa_outbox_route_due_idx on wa_outbox (route, status, next_attempt_at);
-- messages left over from before this change have no owner: stop them instead of letting any backend send them
update wa_outbox set status='failed', error='Not sent: queued before the 005 upgrade (no sender recorded).'
 where route is null and status in ('pending','sending');
