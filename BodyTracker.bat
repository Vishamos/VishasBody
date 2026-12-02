@echo off
rem VishasBody tracker launcher. Extra args are passed to src\main.py (e.g. --debug, --camera 1)
rem Default: runs in the background with a tray icon (no console). --console: console + window shown, like before.
cd /d "%~dp0"

rem Do not call bare "python": on a PC without it, Windows auto-installs the latest Python.
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe" & set "PYW=.venv\Scripts\pythonw.exe") else (set "PY=py -3.12" & set "PYW=pyw -3.12")

rem Install packages with the same Python that runs the tracker, only when something is missing.
%PY% -c "import mediapipe, cv2, websockets, onnxruntime, pystray, PIL" 2>nul || (
    echo [setup] Installing packages from requirements.txt ...
    %PY% -m pip install -r requirements.txt || (
        echo [setup] Install failed. See the messages above.
        pause
        exit /b 1
    )
)

set "CONSOLE="
for %%A in (%*) do if /i "%%A"=="--console" set "CONSOLE=1"

if defined CONSOLE (
    %PY% src\main.py %*
    echo.
    pause
    exit /b
)

rem Background: pythonw has no console. Startup errors are shown in a message box by the tracker.
start "" %PYW% src\main.py %*
