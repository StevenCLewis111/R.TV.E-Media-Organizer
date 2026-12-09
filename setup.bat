@echo off
rem One-time setup: makes a private Python environment (.venv) and installs the add-ons. Run it again any time to update them.
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version || (echo Python isn't installed. Get Python 3.12 from python.org, tick "Add to PATH", then run this again. & pause & exit /b 1)
if not exist .venv %PY% -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
echo.
python main.py --check
echo.
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\R.TV.E Media Organizer.lnk'); $s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='\"%~dp0main.py\"'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0ui\assets\organizer.ico'; $s.Description='R.TV.E Media Organizer'; $s.Save()" && echo Made an R.TV.E Media Organizer shortcut on your desktop.
echo Setup done. Start it with the shortcut on your desktop (or run.bat)
pause
