#!/usr/bin/env python3
"""Run FitSense Web Server (Decoupled Backend + Frontend)."""

import os
import sys
import subprocess

def ensure_dependencies():
    """Kiểm tra và tự động cài đặt thư viện cần thiết nếu còn thiếu."""
    missing = []
    try:
        import fastapi
    except ImportError:
        missing.append("fastapi")
    try:
        import uvicorn
    except ImportError:
        missing.append("uvicorn")

    if missing:
        print("Canh bao: Phat hien thieu thu vien:", ", ".join(missing))
        print("Dang tu dong cai dat cac thu vien can thiet...")
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install"] + missing)
            print("Da cai dat thanh cong:", ", ".join(missing))
        except Exception as exc:
            print("Khong the tu dong cai dat. Vui long chay lenh sau tren PowerShell/CMD:")
            print(f"   pip install -r requirements.txt")
            print(f"   (hoac: {sys.executable} -m pip install fastapi uvicorn)")
            sys.exit(1)

if __name__ == "__main__":
    ensure_dependencies()
    import uvicorn

    print("=" * 60)
    print("Starting FitSense Platform (FastAPI + Modern HTML/CSS/JS)")
    print("Web Application:  http://localhost:8000")
    print("API Documentation: http://localhost:8000/docs")
    print("=" * 60)
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
