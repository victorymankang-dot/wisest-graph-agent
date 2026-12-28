@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python -m pip install -q -r requirements.txt || goto fail
if not exist .env copy .env.example .env >nul
.venv\Scripts\python -m streamlit run app.py
goto end
:fail
echo Install failed. Check Python 3.10+ and network.
:end
pause
