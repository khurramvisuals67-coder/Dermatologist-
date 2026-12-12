"""TEST-ONLY helper. Marks the poster-derived treatment information and concern mappings as 'approved'
so you can see the chatbot answer from them while developing.

!! This is NOT clinic approval. Real approval must come from the doctor via Dashboard > Content review. !!
Poster-only prices (PRP, Subcision) and price conflicts are deliberately NOT touched.
Usage: python scripts/approve_dev_content.py [--revert]
"""
import sys
from pathlib import Path as _P
sys.path.insert(0, str(_P(__file__).resolve().parents[1]))

import psycopg

from app.config import get_settings

revert = "--revert" in sys.argv
with psycopg.connect(get_settings().database_url, prepare_threshold=None, autocommit=True) as c:
    if revert:
        c.execute("update treatment_information set review_status='needs_review', approved_by=null where approved_by='DEV-TEST'")
        print("reverted dev approvals")
    else:
        n = c.execute("update treatment_information set review_status='approved', approved_by='DEV-TEST' where review_status='needs_review'").rowcount
        print(f"approved {n} information rows as DEV-TEST (not real clinic approval)")
