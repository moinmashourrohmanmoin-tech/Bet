#!/usr/bin/env python3
"""এক command-এ Panel API + Worker + Manager চালু করে।

abc.py/ab.py আলাদা file থাকবে, কারণ দুটো আলাদা process।
BOT_TOKEN env না থাকলে Termux-এ hidden prompt নেবে; code-এ token নাই।
"""
import getpass
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

PROCESSES = []


def start(args, env=None):
    proc = subprocess.Popen([sys.executable, *args], env=env)
    PROCESSES.append(proc)
    return proc


def wait_health(url, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                data = json.loads(response.read().decode("utf-8", "ignore"))
                if data.get("ok"):
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


def stop_all():
    for proc in reversed(PROCESSES):
        if proc.poll() is None:
            proc.terminate()
    for proc in reversed(PROCESSES):
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def main():
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        token = getpass.getpass("BOT_TOKEN: ").strip()
    if not token:
        print("BOT_TOKEN লাগবে")
        return 1
    print("[RUN] Panel API চালু হচ্ছে; Tigro login শুধু Telegram Worker-এ হবে")
    panel_env = os.environ.copy(); panel_env["PANEL_NO_LOGIN"] = "1"
    start(["wingo_panel_dragon_api.py"], panel_env)
    if not wait_health("http://127.0.0.1:8768/health"):
        print("[RUN] Panel API ready হয়নি")
        stop_all()
        return 1
    worker_env = os.environ.copy()
    worker_env["PREDICTION_API_URL"] = "http://127.0.0.1:8768/top.json"
    start(["abc.py", "01"], worker_env)
    manager_env = os.environ.copy()
    manager_env["BOT_TOKEN"] = token
    start(["ab.py"], manager_env)
    print("[RUN] Worker + Manager চালু। বন্ধ করতে Ctrl+C")
    try:
        while all(proc.poll() is None for proc in PROCESSES):
            time.sleep(2)
        print("[RUN] একটা process বন্ধ হয়েছে")
        return 1
    except KeyboardInterrupt:
        print("[RUN] বন্ধ হচ্ছে")
        return 0
    finally:
        stop_all()


if __name__ == "__main__":
    raise SystemExit(main())
