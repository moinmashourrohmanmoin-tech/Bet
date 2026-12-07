#!/usr/bin/env python3
"""New Wingo API: live panel + dragon + history signal.

Termux-এ চালালে phone/password শুধু Termux prompt-এ নেবে।
Password/token print বা save হবে না। কোনো bet দেবে না।

Endpoints:
  GET /health
  GET /top.json?balance=30&steps=3&target=40&step=1
  GET /panel
  GET /dragon

Final signal আসে history-র safe_skip_weak নিয়ম থেকে।
Panel শুধু phase/remain gate আর snapshot metadata দেয়;
dragon শুধু metadata। Snapshot/dragon আগাম result guarantee করে না।
"""
import getpass
import hashlib
import json
import random
import threading
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service

GECKO = '/data/data/com.termux/files/usr/bin/geckodriver'
FIREFOX = '/data/data/com.termux/files/usr/bin/firefox'
BASE = 'https://www.tigro999.com'
API_BASE = 'https://api.ar-lottery01.com/api'
HISTORY = ('https://draw.ar-lottery01.com/WinGo/WinGo_30S/'
           'GetHistoryIssuePage.json?pageSize=20&pageNo=1&typeId=1')
MOBILE_UA = ('Mozilla/5.0 (Linux; Android 13; SM-S918B) AppleWebKit/537.36 '
             '(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36')
TOKEN_FROM_URL_JS = "const u=new URL(window.location.href); return u.searchParams.get('Token') || '';"


def do_login(drv, phone, pw):
    drv.get(BASE + '/#/login')
    time.sleep(5)
    inputs = [el for el in drv.find_elements(By.TAG_NAME, 'input') if el.is_displayed()]
    phone_el = pass_el = None
    for el in inputs:
        ph = el.get_attribute('placeholder') or ''
        tp = el.get_attribute('type') or ''
        if ('ফোন' in ph or 'নম্বর' in ph) and tp == 'text':
            phone_el = el
        if tp == 'password':
            pass_el = el
    if not phone_el or not pass_el:
        print('LOGIN FIELDS NOT FOUND', flush=True)
        return False
    phone_el.click(); phone_el.send_keys(phone); time.sleep(0.5)
    pass_el.click(); pass_el.send_keys(pw); time.sleep(0.5)
    for b in drv.find_elements(By.TAG_NAME, 'button'):
        if b.is_displayed() and (b.text or '').strip() == 'প্রবেশ করুন':
            b.click(); break
    for i in range(30):
        time.sleep(1)
        if '/login' not in (drv.current_url or ''):
            print(f'LOGIN OK after {i + 1}s', flush=True)
            return True
    print('LOGIN FAILED', flush=True)
    return False


def sign_params(params):
    clean = {k: v for k, v in params.items()
             if v is not None and v != '' and k != 'signature'}
    ordered = {k: clean[k] for k in sorted(clean)}
    return hashlib.md5(json.dumps(ordered, separators=(',', ':')).encode()).hexdigest()


class Api:
    def __init__(self, token):
        self.token = token

    def get(self, path, params):
        p = dict(params)
        p['random'] = random.randint(100000000000, 999999999999)
        p['signature'] = sign_params(p)
        p['timestamp'] = int(time.time())
        url = API_BASE + path + '?' + urllib.parse.urlencode(p)
        req = urllib.request.Request(url, headers={
            'Authorization': f'Bearer {self.token}', 'User-Agent': MOBILE_UA,
            'Origin': BASE, 'Referer': BASE + '/',
        })
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                self._refresh(r.headers)
                return r.status, r.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as e:
            self._refresh(e.headers)
            return e.code, e.read().decode('utf-8', 'replace')
        except Exception as e:
            return 0, f'EXC {type(e).__name__}: {e}'

    def _refresh(self, headers):
        try:
            auth = headers.get('Authorization') or headers.get('authorization') or ''
        except Exception:
            auth = ''
        if auth.lower().startswith('bearer '):
            auth = auth[7:].strip()
        if auth:
            self.token = auth


def parse_json(body):
    try:
        return json.loads(body)
    except Exception:
        return None


def inner_data(body):
    data = parse_json(body)
    if isinstance(data, dict) and isinstance(data.get('data'), dict):
        return data['data']
    return {}


def snapshot_side(items):
    big = sum(float(x.get('percent') or 0) for x in items
              if isinstance(x, dict) and int(x.get('number', -1)) >= 5)
    small = sum(float(x.get('percent') or 0) for x in items
                if isinstance(x, dict) and 0 <= int(x.get('number', -1)) <= 4)
    side = 'BIG' if big > small else 'SMALL' if small > big else 'EQUAL'
    return side, big, small


def panel_sample(body):
    d = inner_data(body)
    snap = d.get('snapshot') if isinstance(d.get('snapshot'), dict) else {}
    items = snap.get('list') if isinstance(snap.get('list'), list) else []
    side, big, small = snapshot_side(items)
    remain = None
    try:
        remain = round((float(d['endTime']) - float(d['serverTime'])) / 1000)
    except Exception:
        pass
    top = sorted(
        [x for x in items if isinstance(x, dict)],
        key=lambda x: float(x.get('percent') or 0), reverse=True)[:3]
    return {
        'issue': str(d.get('currentIssueNumber') or d.get('issueNumber') or ''),
        'phase': d.get('phase'), 'remain': remain,
        'snap_no': snap.get('snapNo'), 'side': side,
        'big_pct': big, 'small_pct': small,
        'top': [(x.get('number'), x.get('percent'), x.get('rank')) for x in top],
        'keys': sorted(d.keys()),
    }



HISTORY_URL = (
    "https://draw.ar-lottery01.com/WinGo/WinGo_30S/"
    "GetHistoryIssuePage.json"
)
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 13; Mobile)",
    "Accept": "application/json",
}
_cache = {"at": 0.0, "rows": []}


def find_rows(obj):
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for key in ("list", "data", "result", "rows", "items"):
            found = find_rows(obj.get(key))
            if found:
                return found
        for value in obj.values():
            found = find_rows(value)
            if found:
                return found
    return []


def parse_history(data):
    rows = []
    seen = set()
    for row in find_rows(data):
        if not isinstance(row, dict):
            continue
        try:
            number = int(row.get("number"))
        except Exception:
            continue
        issue = str(row.get("issueNumber") or "")
        if issue and issue in seen:
            continue
        seen.add(issue)
        rows.append({
            "issue": issue,
            "number": number,
            "side": "BIG" if number >= 5 else "SMALL",
        })
    return rows


def fetch_history():
    if time.time() - _cache["at"] < 5 and _cache["rows"]:
        return _cache["rows"]
    req = urllib.request.Request(HISTORY_URL, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as response:
        data = json.loads(response.read().decode("utf-8", "ignore"))
    rows = parse_history(data)
    if rows:
        _cache.update(at=time.time(), rows=rows)
    return rows


def make_plan(balance, steps):
    """Match fix26's approximately 47%-of-balance cycle plan."""
    balance = float(balance)
    steps = max(2, min(6, int(steps)))
    if balance <= 0:
        return []
    cycle_budget = balance * 0.47
    first = cycle_budget / ((2 ** steps) - 1)
    float_steps = [round(first * (2 ** i), 2) for i in range(steps)]
    float_steps[-1] = round(
        float_steps[-1] + round(cycle_budget - sum(float_steps), 2), 2
    )
    plan = [max(1, int(round(value))) for value in float_steps]
    if sum(plan) > balance:
        overflow = int(sum(plan) - balance)
        plan[-1] = max(1, plan[-1] - overflow)
    return plan


def pick_signal(sides):
    if len(sides) < 10:
        return None, 0, "SKIP_NOT_ENOUGH_HISTORY", 0
    streak = 1
    for side in sides[1:]:
        if side != sides[0]:
            break
        streak += 1
    last10 = sides[:10]
    if streak >= 3:
        return (
            "SMALL" if sides[0] == "BIG" else "BIG",
            59,
            f"STREAK_{streak}_REVERSAL",
            streak,
        )
    if last10.count("BIG") >= 8:
        return "SMALL", 59, "LAST10_BIG_IMBALANCE", streak
    if last10.count("SMALL") >= 8:
        return "BIG", 59, "LAST10_SMALL_IMBALANCE", streak
    return None, 50, "SKIP_WEAK_SIGNAL", streak



STATE = {
    "ready": False,
    "updated_at": 0,
    "panel": {},
    "dragon": [],
    "error": "STARTING",
}
LOCK = threading.Lock()
DROP_KEYS = {
    "token", "password", "phone", "mobile", "account", "user", "userid",
    "uid", "authorization", "signature",
}


def sanitize(value, depth=0):
    if depth > 5:
        return None
    if isinstance(value, dict):
        return {
            str(k): sanitize(v, depth + 1)
            for k, v in value.items()
            if str(k).lower() not in DROP_KEYS
        }
    if isinstance(value, list):
        return [sanitize(v, depth + 1) for v in value[:30]]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def dragon_rows(body):
    data = parse_json(body)
    inner = data.get("data") if isinstance(data, dict) else None
    rows = []
    if isinstance(inner, list):
        rows = inner
    elif isinstance(inner, dict):
        for key in ("list", "rows", "items", "records", "data"):
            if isinstance(inner.get(key), list):
                rows = inner[key]
                break
        if not rows:
            rows = [inner]
    clean = [sanitize(row) for row in rows if isinstance(row, dict)]
    wingo = [
        row for row in clean
        if "WinGo_30S" in json.dumps(row, ensure_ascii=False)
    ]
    return wingo or clean[:20]


PANEL_API = None

def refresh_loop(api):
    while True:
        if not api.token:
            with LOCK:
                STATE.update(ready=False, updated_at=time.time(), error="WAITING_WORKER_TOKEN")
            time.sleep(2)
            continue
        try:
            panel_status, panel_body = api.get(
                "/Energy/GetPanel",
                {"gameCode": "WinGo_30S", "language": "bn"},
            )
            dragon_status, dragon_body = api.get(
                "/Lottery/GetDragonList",
                {"language": "bn"},
            )
            panel = panel_sample(panel_body)
            panel_data = inner_data(panel_body)
            panel.update({
                "http_status": panel_status,
                "repeat_numbers": sanitize(panel_data.get("repeatNumbers")),
                "unlocked_numbers": sanitize(panel_data.get("unlockedNumbers")),
            })
            error = ""
            if panel_status != 200 or not panel.get("issue"):
                error = f"PANEL_HTTP_{panel_status}"
            elif dragon_status != 200:
                error = f"DRAGON_HTTP_{dragon_status}"
            with LOCK:
                STATE.update(
                    ready=not error,
                    updated_at=time.time(),
                    panel=panel,
                    dragon=dragon_rows(dragon_body),
                    error=error,
                )
        except Exception as exc:
            with LOCK:
                STATE.update(
                    ready=False,
                    updated_at=time.time(),
                    error=f"REFRESH_{type(exc).__name__}",
                )
        time.sleep(5)


def build(balance=30, steps=3, target=40, step=1):
    steps = max(2, min(6, int(steps)))
    step = max(1, min(steps, int(step)))
    plan = make_plan(balance, steps)
    with LOCK:
        state = {
            "ready": STATE["ready"],
            "updated_at": STATE["updated_at"],
            "panel": dict(STATE["panel"]),
            "dragon": list(STATE["dragon"]),
            "error": STATE["error"],
        }
    result = {
        "prediction": None,
        "confidence": 0,
        "period": state["panel"].get("issue"),
        "pattern": "",
        "engine_name": "DRX_PANEL_DRAGON_HISTORY",
        "action": "SKIP",
        "balance": balance,
        "steps": steps,
        "step": step,
        "target": target,
        "plan": plan,
        "stake": None,
        "reserve": round(float(balance) - sum(plan), 2) if plan else balance,
        "panel": state["panel"],
        "dragon": state["dragon"],
        "history": [],
        "source": "LIVE_PANEL_DRAGON_HISTORY",
        "demo": False,
        "guarantee": False,
    }
    if target > 0 and balance >= target:
        result.update(action="STOP_TARGET", pattern="TARGET_REACHED_AUTO_STOP")
        return result
    if not plan or sum(plan) > balance:
        result.update(action="STOP_LOW_BALANCE",
                      pattern="BALANCE_TOO_LOW_FOR_SELECTED_STEPS")
        return result
    if not state["ready"] or time.time() - state["updated_at"] > 15:
        result["pattern"] = state["error"] or "PANEL_NOT_READY"
        return result
    if state["panel"].get("phase") != "Betting":
        result["pattern"] = f"SKIP_PHASE_{state['panel'].get('phase')}"
        return result
    remain = state["panel"].get("remain")
    if remain is not None and remain < 5:
        result["pattern"] = "SKIP_TOO_LATE"
        return result
    try:
        rows = fetch_history()
    except Exception as exc:
        result["pattern"] = f"HISTORY_FETCH_FAILED:{type(exc).__name__}"
        return result
    sides = [row["side"] for row in rows]
    prediction, confidence, pattern, streak = pick_signal(sides)
    result.update(
        prediction=prediction,
        confidence=confidence,
        pattern=pattern,
        action="BET" if prediction else "SKIP",
        streak=streak,
        last10_big=sides[:10].count("BIG"),
        last10_small=sides[:10].count("SMALL"),
        history=rows[:20],
    )
    if prediction:
        result["stake"] = plan[step - 1]
    return result


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)

        def num(name, default):
            try:
                return float(query.get(name, [default])[0])
            except Exception:
                return float(default)

        with LOCK:
            state = dict(STATE)
        if parsed.path == "/health":
            self.send_json({
                "ok": True,
                "ready": bool(state["ready"]),
                "server": "DRX_PANEL_DRAGON_API",
                "error": state["error"],
                "guarantee": False,
            })
        elif parsed.path == "/panel":
            self.send_json({"panel": state["panel"], "error": state["error"]})
        elif parsed.path == "/dragon":
            self.send_json({"dragon": state["dragon"], "error": state["error"]})
        elif parsed.path in ("/top.json", "/plan"):
            self.send_json(build(
                balance=num("balance", 30),
                steps=int(num("steps", 3)),
                target=num("target", 40),
                step=int(num("step", 1)),
            ))
        else:
            self.send_json({"error": "not found"}, status=404)

    def do_POST(self):
        # fix33: Worker-এর একই login session থেকে token নাও; আলাদা login নয়।
        if urlparse(self.path).path != "/token":
            self.send_json({"error": "not found"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(length).decode("utf-8", "ignore") or "{}")
            token = str(data.get("token") or "")
        except Exception:
            token = ""
        if not token or PANEL_API is None:
            self.send_json({"ok": False}, status=400)
            return
        PANEL_API.token = token
        print(f"[PANEL] Worker token received len={len(token)}", flush=True)
        self.send_json({"ok": True, "token_len": len(token)})


def login_token():
    print("=== NEW WINGO PANEL+DRAGON API ===", flush=True)
    print("কোনো bet হবে না। Password/token print হবে না।", flush=True)
    phone = input("Phone (10 digit, 0 ছাড়া): ").strip()
    try:
        password = getpass.getpass("Password (শুধু এই Termux-এ): ")
    except Exception:
        password = input("Password: ")
    opts = Options()
    opts.binary_location = FIREFOX
    opts.add_argument("-headless")
    opts.add_argument("--width=412")
    opts.add_argument("--height=915")
    opts.set_preference("general.useragent.override", MOBILE_UA)
    driver = webdriver.Firefox(
        service=Service(executable_path=GECKO), options=opts
    )
    try:
        if not do_login(driver, phone, password):
            return ""
        time.sleep(3)
        lottery_url = driver.execute_script(
            "return localStorage.getItem('lotteryLoginUrl') || '';"
        )
        if not lottery_url:
            print("lotteryLoginUrl পাওয়া যায় নাই", flush=True)
            return ""
        driver.get(lottery_url)
        for _ in range(10):
            time.sleep(2)
            try:
                token = driver.execute_script(TOKEN_FROM_URL_JS)
            except Exception:
                token = ""
            if token:
                print(f"TOKEN OK len={len(token)}", flush=True)
                return token
        print("TOKEN পাওয়া যায় নাই", flush=True)
        return ""
    finally:
        try:
            driver.quit()
        except Exception:
            pass


if __name__ == "__main__":
    if os.environ.get("PANEL_NO_LOGIN") == "1":
        token = ""
        print("[PANEL] Worker login-এর token-এর অপেক্ষা; আলাদা Tigro login হবে না", flush=True)
    else:
        token = login_token()
        if not token:
            raise SystemExit(1)
    PANEL_API = Api(token)
    threading.Thread(target=refresh_loop, args=(PANEL_API,), daemon=True).start()
    print("[PANEL+DRAGON API] http://127.0.0.1:8768/top.json", flush=True)
    ThreadingHTTPServer(("127.0.0.1", 8768), Handler).serve_forever()
