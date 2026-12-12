"""Load test. Starts its OWN backend copy on port 8001 (scheduler off, rate limits raised because all simulated users come
from one machine) and never touches the live server. It uses the real database, so it deletes everything it creates
(its chat sessions, and patients with phone prefix 0399).

    python scripts/load_test.py rules     # menu / price / procedure messages (no AI)
    python scripts/load_test.py ai-sim    # AI path against a FAKE Groq (0.8 s delay): tests OUR server, uses no quota
    python scripts/load_test.py ai-real   # small bursts against the REAL Groq (uses about 60 requests of your quota)
    python scripts/load_test.py booking   # many users try to take the same slot
    options: --levels 5,10,25,50
"""
import asyncio
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
import httpx
import psycopg

from app.config import get_settings

BASE = "http://127.0.0.1:8001"
SESSIONS: list[str] = []
FALLBACK_MARK = "I can help with the clinic's treatments and listed prices"
RULE_MESSAGES = ["menu:root", "hydrafacial price", "how many sessions for laser hair removal"]


class FakeGroq(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length", 0)))
        time.sleep(0.8)
        body = json.dumps({"choices": [{"message": {"content": '{"tool":"small_talk","args":{}}'}}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def start_server(fake: bool):
    env = dict(os.environ, SCHEDULER_ENABLED="false", RATE_LIMIT_IP_PER_MINUTE="1000000", RATE_LIMIT_NEW_SESSIONS_PER_HOUR="1000000",
               RATE_LIMIT_MESSAGES_PER_MINUTE="1000", TRUST_PROXY_HEADERS="false", PYTHONIOENCODING="utf-8")
    if fake:
        srv = ThreadingHTTPServer(("127.0.0.1", 8002), FakeGroq)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        env.update(GROQ_BASE_URL="http://127.0.0.1:8002", GROQ_API_KEY="fake", LLM_MODE="groq")
    log = open(ROOT.parent / "logs" / "loadtest.log", "a", encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001"],
                         env=env, stdout=log, stderr=log)
    for _ in range(90):
        try:
            if httpx.get(BASE + "/api/health", timeout=5).status_code == 200:
                return p
        except Exception:
            time.sleep(1)
    p.kill()
    sys.exit("test server did not start (see logs/loadtest.log)")


async def new_session(cl) -> tuple[str, dict]:
    r = await cl.post("/api/chat/sessions")
    r.raise_for_status()
    j = r.json()
    SESSIONS.append(j["session_id"])
    return j["session_id"], {"X-Session-Token": j["token"]}


async def setup(cl, n):
    gate = asyncio.Semaphore(8)

    async def one():
        async with gate:
            return await new_session(cl)
    return await asyncio.gather(*[one() for _ in range(n)])


async def say(cl, sid, h, msg):
    t = time.perf_counter()
    try:
        r = await cl.post("/api/chat/message", json={"session_id": sid, "message": msg}, headers=h)
        j = r.json()
        ok = r.status_code == 200 and j.get("intent") != "error"
        return ok, time.perf_counter() - t, str(r.status_code), j.get("reply", "")
    except Exception as e:
        return False, time.perf_counter() - t, type(e).__name__, ""


def report(label, results, wall, extra=""):
    lat = sorted(x[1] for x in results)
    ok = sum(1 for x in results if x[0])
    bad: dict = {}
    for x in results:
        if not x[0]:
            bad[x[2]] = bad.get(x[2], 0) + 1
    p95 = lat[max(0, int(len(lat) * 0.95) - 1)]
    print(f"{label:>10} | ok {ok:>3}/{len(results):<3} | typical {statistics.median(lat):6.1f}s | 95% under {p95:6.1f}s | "
          f"slowest {lat[-1]:6.1f}s | {len(results) / wall:5.1f} msg/s {extra} {bad or ''}", flush=True)


async def run_messages(kind, levels):
    limits = httpx.Limits(max_connections=500, max_keepalive_connections=500)
    async with httpx.AsyncClient(base_url=BASE, timeout=90, limits=limits) as cl:
        for n in levels:
            users = await setup(cl, n)

            async def user(i, sid, h):
                msgs = RULE_MESSAGES if kind == "rules" else [f"my sister told me about you {uuid.uuid4().hex[:8]}"]
                return [await say(cl, sid, h, m) for m in msgs]
            t = time.perf_counter()
            res = [r for group in await asyncio.gather(*[user(i, *u) for i, u in enumerate(users)]) for r in group]
            wall = time.perf_counter() - t
            extra = ""
            if kind != "rules":
                extra = f"| AI answered {sum(1 for r in res if r[0] and FALLBACK_MARK not in r[3])}/{len(res)}"
            report(f"{n} users", res, wall, extra)
            if kind == "ai-real" and n != levels[-1]:
                print("           (waiting 65 s so Groq's per-minute quota refills)", flush=True)
                await asyncio.sleep(65)


async def run_booking(n=20):
    async with httpx.AsyncClient(base_url=BASE, timeout=90) as cl:
        users = await setup(cl, n)
        days = (await cl.get("/api/public/calendar")).json()["dates"]
        day = days[-1]                                       # far in the future, away from real bookings
        slot = (await cl.get(f"/api/public/slots?day={day}")).json()["slots"][-1]

        async def book(i, sid, h):
            t = time.perf_counter()
            r = await cl.post("/api/chat/book", headers=h, json={"session_id": sid, "name": "Load Test", "phone": f"0399{i:07d}",
                              "concern": "load test", "doctor_id": slot["doctor_id"], "date": day, "start": slot["start"]})
            return r.status_code, time.perf_counter() - t
        res = await asyncio.gather(*[book(i, *u) for i, u in enumerate(users)])
        codes = [c for c, _ in res]
        print(f"{n} users booked the same slot at once: {codes.count(200)} got it, {codes.count(409)} told 'time taken', "
              f"{n - codes.count(200) - codes.count(409)} other {sorted(set(codes))}; slowest {max(t for _, t in res):.1f}s")


def cleanup():
    with psycopg.connect(get_settings().database_url, prepare_threshold=None) as c:
        ids = [r[0] for r in c.execute("select id from patients where phone_normalized like '0399%'").fetchall()]
        if ids:
            for tbl in ("notifications", "appointments"):
                c.execute(f"delete from {tbl} where patient_id = any(%s)", (ids,))
        if SESSIONS:
            for s in SESSIONS:
                c.execute("delete from notifications where dedupe_key like %s", (f"human:{s}%",))
            c.execute("delete from chat_sessions where id = any(%s::uuid[])", (SESSIONS,))
        if ids:
            c.execute("delete from patients where id = any(%s)", (ids,))
        print(f"cleanup: removed {len(SESSIONS)} test chats and {len(ids)} test patients; "
              f"real patients in database: {c.execute('select count(*) from patients').fetchone()[0]}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "rules"
    default = {"rules": "1,5,10,25,50", "ai-sim": "5,10,25,50", "ai-real": "5,15,40"}.get(mode, "20")
    levels = [int(x) for x in (sys.argv[sys.argv.index("--levels") + 1] if "--levels" in sys.argv else default).split(",")]
    server = start_server(fake=mode == "ai-sim")
    try:
        asyncio.run(run_booking(levels[0]) if mode == "booking" else run_messages(mode, levels))
    finally:
        try:
            cleanup()
        finally:
            subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"], capture_output=True)
