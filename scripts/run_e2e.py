import subprocess
import time
import sys
import os
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not VENV_PY.exists():
    VENV_PY = ROOT.parent / "tekion-mvp_new" / ".venv" / "Scripts" / "python.exe"

def wait_for_url(url, timeout=30):
    start = time.time()
    while time.time() - start < timeout:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.5)
    return False

def main():
    print("Starting backend uvicorn on port 8000...", flush=True)
    be_proc = subprocess.Popen(
        [str(VENV_PY), "-m", "uvicorn", "app.main:app", "--app-dir", "backend", "--host", "127.0.0.1", "--port", "8000"],
        cwd=str(ROOT)
    )

    print("Starting frontend vite on port 5173...", flush=True)
    npm_cmd = "npm.cmd" if sys.platform == "win32" else "npm"
    fe_proc = subprocess.Popen(
        [npm_cmd, "run", "dev"],
        cwd=str(FRONTEND),
        shell=(sys.platform == "win32")
    )

    try:
        if not wait_for_url("http://127.0.0.1:8000/api/v1/state", timeout=30):
            print("ERROR: Backend failed to start in 30 seconds", flush=True)
            sys.exit(1)
        print("Backend ready!", flush=True)

        if not wait_for_url("http://127.0.0.1:5173", timeout=30):
            print("ERROR: Frontend failed to start in 30 seconds", flush=True)
            sys.exit(1)
        print("Frontend ready!", flush=True)

        print("\nRunning Playwright E2E tests...", flush=True)
        npx_cmd = "npx.cmd" if sys.platform == "win32" else "npx"
        extra_args = sys.argv[1:]
        res = subprocess.run(
            [npx_cmd, "playwright", "test", "--reporter=list", *extra_args],
            cwd=str(FRONTEND),
            shell=(sys.platform == "win32")
        )
        print(f"\nPlaywright exit code: {res.returncode}", flush=True)
        sys.exit(res.returncode)

    finally:
        print("Stopping servers...", flush=True)
        try:
            fe_proc.terminate()
        except Exception:
            pass
        try:
            be_proc.terminate()
        except Exception:
            pass
        if sys.platform == "win32":
            os.system("taskkill /f /im uvicorn.exe >nul 2>&1")
            os.system("for /f \"tokens=5\" %a in ('netstat -aon ^| findstr :8000') do taskkill /f /pid %a >nul 2>&1")
            os.system("for /f \"tokens=5\" %a in ('netstat -aon ^| findstr :5173') do taskkill /f /pid %a >nul 2>&1")

if __name__ == "__main__":
    main()
