"""Apply SQL files to DATABASE_URL in order.  Usage (from backend/):
    python scripts/apply_sql.py schema      # supabase/migrations/*.sql
    python scripts/apply_sql.py reference   # supabase/seed/001_reference_data.sql  (real price list + review flags)
    python scripts/apply_sql.py demo        # supabase/seed/002_demo_data.sql       (FAKE test patients; local only)
    python scripts/apply_sql.py all
"""
import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parents[1]))
from pathlib import Path

import psycopg

from app.config import get_settings

ROOT = Path(__file__).resolve().parents[2] / "supabase"
SETS = {
    "schema": sorted((ROOT / "migrations").glob("*.sql")),
    "reference": [ROOT / "seed" / "001_reference_data.sql"],
    "demo": [ROOT / "seed" / "002_demo_data.sql"],
}
SETS["all"] = SETS["schema"] + SETS["reference"] + SETS["demo"]

def run_schema(c):
    """Apply migrations in order and remember which ones ran (table schema_migrations), so it is safe to re-run.
    A database created before tracking existed (001 already applied) is detected and 001 is recorded, not re-run."""
    c.execute("create table if not exists schema_migrations (filename text primary key, applied_at timestamptz not null default now())")
    c.execute("alter table schema_migrations enable row level security")   # like every other table: closed to the browser roles
    done = {r[0] for r in c.execute("select filename from schema_migrations").fetchall()}
    has_001 = c.execute("select to_regclass('public.clinic_settings') is not null").fetchone()[0]
    for f in SETS["schema"]:
        if f.name in done:
            print("already applied", f.name)
            continue
        if f.name.startswith("001_") and has_001:
            print("001 tables already exist: recording it without re-running")
        else:
            print("applying", f.relative_to(ROOT.parent))
            c.execute(f.read_text(encoding="utf-8"))
        c.execute("insert into schema_migrations (filename) values (%s)", (f.name,))


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which not in SETS:
        sys.exit(__doc__)
    with psycopg.connect(get_settings().database_url, prepare_threshold=None, autocommit=True) as c:
        if which in ("schema", "all"):
            run_schema(c)
        for f in (SETS["reference"] if which in ("reference", "all") else []) + (SETS["demo"] if which in ("demo", "all") else []):
            print("applying", f.relative_to(ROOT.parent))
            c.execute(f.read_text(encoding="utf-8"))
    print("done")
