-- ClinicFlow AI: core schema (Supabase PostgreSQL)
-- Aftab Afzal Aesthetics, Jhelum. LOCAL TESTING PROTOTYPE.
--
-- Conventions
--   * UUID primary keys, timestamptz audit columns.
--   * weekday: 0 = Monday ... 6 = Sunday (same as Python's date.weekday()).
--   * All clinic times are wall-clock times in the clinic time zone (Asia/Karachi).
--   * No vector / embedding columns anywhere. Retrieval is plain SQL.
--   * Row Level Security is ENABLED on every table with NO policies: the Supabase
--     anon/authenticated roles (browser) can read nothing. Only the backend, which
--     connects with the database owner credentials, can read or write.

create extension if not exists pgcrypto;
create extension if not exists btree_gist;
create extension if not exists pg_trgm;

create or replace function set_updated_at() returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

-- ---------------------------------------------------------------- settings
create table clinic_settings (
  key          text primary key,
  value        jsonb,
  is_confirmed boolean not null default false,   -- false = TEST VALUE / clinic to confirm
  note         text,
  updated_at   timestamptz not null default now()
);

-- ----------------------------------------------------------------- doctors
create table doctors (
  id                uuid primary key default gen_random_uuid(),
  name              text not null,
  role              text,
  is_name_confirmed boolean not null default false,
  is_active         boolean not null default true,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);

create table doctor_schedules (
  id                    uuid primary key default gen_random_uuid(),
  doctor_id             uuid not null references doctors(id) on delete cascade,
  weekday               smallint not null check (weekday between 0 and 6),
  start_time            time not null,
  end_time              time not null,
  slot_duration_minutes integer not null default 30 check (slot_duration_minutes > 0),
  break_start           time,
  break_end             time,
  is_active             boolean not null default true,
  note                  text,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now(),
  unique (doctor_id, weekday),
  check (end_time > start_time),
  check ((break_start is null) = (break_end is null)),
  check (break_start is null or (break_end > break_start))
);

create table schedule_exceptions (
  id             uuid primary key default gen_random_uuid(),
  doctor_id      uuid not null references doctors(id) on delete cascade,
  exception_date date not null,
  start_time     time,                 -- null start/end = whole day
  end_time       time,
  exception_type text not null check (exception_type in ('leave','holiday','blocked','extra_hours')),
  note           text,
  created_at     timestamptz not null default now(),
  check ((start_time is null) = (end_time is null)),
  check (start_time is null or end_time > start_time),
  check (exception_type <> 'extra_hours' or start_time is not null)
);
create index on schedule_exceptions (doctor_id, exception_date);

-- ---------------------------------------------------------------- patients
create table patients (
  id               uuid primary key default gen_random_uuid(),
  full_name        text not null,
  phone            text not null,
  phone_normalized text not null unique,       -- digits only, 03xxxxxxxxx form
  patient_type     text not null default 'new' check (patient_type in ('new','existing')),
  notes            text,                        -- restricted, staff-only
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);
create index patients_name_trgm on patients using gin (full_name gin_trgm_ops);

-- ------------------------------------------- treatments, prices, information
create table treatment_categories (
  id            uuid primary key default gen_random_uuid(),
  name          text not null unique,
  description   text,
  display_order integer not null default 0,
  is_active     boolean not null default true
);

create table treatments (
  id                       uuid primary key default gen_random_uuid(),
  category_id              uuid references treatment_categories(id),
  name                     text not null unique,
  normalized_name          text not null,
  description              text,
  session_information      text,
  clinical_disclaimer      text,
  default_duration_minutes integer check (default_duration_minutes is null or default_duration_minutes > 0),
  is_active                boolean not null default true,
  source_reference         text,
  display_order            integer not null default 0,
  created_at               timestamptz not null default now(),
  updated_at               timestamptz not null default now()
);
create index on treatments (category_id);

create table treatment_aliases (
  id           uuid primary key default gen_random_uuid(),
  treatment_id uuid not null references treatments(id) on delete cascade,
  alias        text not null,
  unique (treatment_id, alias)
);

create table treatment_prices (
  id               uuid primary key default gen_random_uuid(),
  treatment_id     uuid not null references treatments(id) on delete cascade,
  variant_name     text not null,
  price_pkr        numeric(12,0) check (price_pkr is null or price_pkr >= 0),
  price_type       text not null check (price_type in
                    ('fixed','starting_at','depends_on_area','depends_on_brand',
                     'depends_on_graft_count','quote_required')),
  price_note       text,
  source_type      text not null default 'price_list' check (source_type in ('price_list','poster','clinic_approved')),
  source_reference text,
  review_status    text not null default 'approved' check (review_status in ('needs_review','approved','rejected')),
  effective_from   date,
  effective_to     date,
  is_active        boolean not null default true,
  display_order    integer not null default 0,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now()
);
create index on treatment_prices (treatment_id);

create table concerns (
  id      uuid primary key default gen_random_uuid(),
  slug    text not null unique,
  name    text not null,
  aliases text[] not null default '{}'
);

create table treatment_concerns (
  id               uuid primary key default gen_random_uuid(),
  treatment_id     uuid not null references treatments(id) on delete cascade,
  concern_id       uuid not null references concerns(id) on delete cascade,
  variant_names    text[],                 -- null = every variant; else only these variants
  source_reference text,
  review_status    text not null default 'approved' check (review_status in ('needs_review','approved','rejected')),
  unique (treatment_id, concern_id)
);

create table treatment_information (
  id               uuid primary key default gen_random_uuid(),
  treatment_id     uuid not null references treatments(id) on delete cascade,
  information_type text not null check (information_type in
                    ('description','faq','preparation','aftercare','session_guidance','limitation')),
  question         text,
  answer           text not null,
  source_type      text not null check (source_type in ('clinic_voice_note','poster','price_list','clinic_approved')),
  source_reference text,
  review_status    text not null default 'needs_review' check (review_status in ('needs_review','approved','rejected')),
  approved_by      text,
  updated_at       timestamptz not null default now()
);
create index on treatment_information (treatment_id, review_status);

-- Items the clinic must confirm (conflicts, gaps, ambiguities). Never silently resolved.
create table data_review_flags (
  id          uuid primary key default gen_random_uuid(),
  topic       text not null,
  detail      text not null,
  severity    text not null default 'medium' check (severity in ('low','medium','high')),
  status      text not null default 'open' check (status in ('open','resolved')),
  created_at  timestamptz not null default now(),
  resolved_at timestamptz
);

-- ------------------------------------------------------------ appointments
create table appointments (
  id                   uuid primary key default gen_random_uuid(),
  patient_id           uuid not null references patients(id),
  doctor_id            uuid not null references doctors(id),
  treatment_id         uuid references treatments(id),
  appointment_date     date not null,
  start_time           time not null,
  end_time             time not null,
  status               text not null check (status in
                        ('requested','pending_approval','confirmed','rescheduled','cancelled','completed','no_show')),
  patient_concern      text,
  patient_note         text,
  appointment_fee_pkr  numeric(12,0),           -- NULL until the clinic confirms a fee policy
  booking_source       text not null default 'local_chatbot' check (booking_source in ('local_chatbot','whatsapp','staff')),
  chat_session_id      uuid,
  cancel_reason        text,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now(),
  check (end_time > start_time)
);
create index on appointments (appointment_date, status);
create index on appointments (patient_id);
create index on appointments (doctor_id, appointment_date);

-- Database-level double-booking guard: two live appointments for the same doctor can
-- never overlap, even if two requests race. Live = anything still holding the slot.
alter table appointments add constraint appointments_no_overlap exclude using gist (
  doctor_id with =,
  tsrange((appointment_date + start_time), (appointment_date + end_time), '[)') with &&
) where (status in ('requested','pending_approval','confirmed','rescheduled'));

-- ----------------------------------------------------- treatment plans
create table treatment_plans (
  id                    uuid primary key default gen_random_uuid(),
  patient_id            uuid not null references patients(id),
  doctor_id             uuid references doctors(id),
  treatment_id          uuid not null references treatments(id),
  start_date            date not null,
  end_date              date,
  frequency_description text,          -- entered by the doctor, never inferred
  planned_sessions      integer check (planned_sessions is null or planned_sessions > 0),
  completed_sessions    integer not null default 0 check (completed_sessions >= 0),
  next_followup_date    date,
  status                text not null default 'active' check (status in ('active','paused','completed','cancelled')),
  doctor_instructions   text,          -- internal, staff only
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);
create index on treatment_plans (patient_id);
create index on treatment_plans (status, next_followup_date);

create table treatment_sessions (
  id                 uuid primary key default gen_random_uuid(),
  treatment_plan_id  uuid not null references treatment_plans(id) on delete cascade,
  session_number     integer not null check (session_number > 0),
  scheduled_date     date,
  completed_date     date,
  status             text not null default 'planned' check (status in ('planned','completed','missed','cancelled')),
  staff_note         text,
  unique (treatment_plan_id, session_number)
);

-- ----------------------------------------------------------- notifications
create table notifications (
  id                 uuid primary key default gen_random_uuid(),
  recipient_role     text not null default 'doctor_admin',
  notification_type  text not null check (notification_type in
                      ('new_appointment_request','appointment_confirmed','appointment_cancelled',
                       'appointment_rescheduled','appointment_upcoming','followup_due',
                       'followup_overdue','patient_note','staff_task')),
  title              text not null,
  message            text not null,
  patient_id         uuid references patients(id) on delete set null,
  appointment_id     uuid references appointments(id) on delete set null,
  treatment_plan_id  uuid references treatment_plans(id) on delete set null,
  due_at             timestamptz,
  is_read            boolean not null default false,
  read_at            timestamptz,
  delivery_channel   text not null default 'dashboard',
  delivery_status    text not null default 'created' check (delivery_status in ('created','sent','acknowledged')),
  acknowledged_at    timestamptz,
  dedupe_key         text unique,       -- idempotency: scheduler reruns cannot duplicate
  created_at         timestamptz not null default now()
);
create index on notifications (is_read, created_at desc);

-- ---------------------------------------------------------------- chat log
create table chat_sessions (
  id                  uuid primary key default gen_random_uuid(),
  patient_id          uuid references patients(id) on delete set null,
  verified_patient_id uuid references patients(id) on delete set null,
  verified_at         timestamptz,
  language            text,
  state               jsonb not null default '{}'::jsonb,   -- booking flow state
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now()
);

create table chat_messages (
  id          uuid primary key default gen_random_uuid(),
  session_id  uuid not null references chat_sessions(id) on delete cascade,
  role        text not null check (role in ('user','assistant','system')),
  content     text not null,
  intent      text,
  record_ids  jsonb,
  created_at  timestamptz not null default now()
);
create index on chat_messages (session_id, created_at);

-- --------------------------------------------------------- updated_at triggers
do $$
declare t text;
begin
  foreach t in array array['doctors','doctor_schedules','patients','treatments','treatment_prices',
                           'treatment_information','appointments','treatment_plans','chat_sessions','clinic_settings']
  loop
    execute format('create trigger trg_%1$s_updated before update on %1$s
                    for each row execute function set_updated_at()', t);
  end loop;
end $$;

-- ----------------------------------------------------------- row level security
do $$
declare t text;
begin
  for t in select tablename from pg_tables where schemaname = 'public'
  loop
    execute format('alter table %I enable row level security', t);
  end loop;
end $$;
