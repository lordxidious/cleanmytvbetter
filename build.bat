@echo off
rem CleanYourTVBetter builder (admin menu). Double-click, or run from a console.
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if %errorlevel%==0 ( set "PY=py -3" ) else (
  where python >nul 2>&1
  if errorlevel 1 (
    echo PYTHON WAS NOT FOUND.
    where winget >nul 2>&1
    if errorlevel 1 ( echo INSTALL IT FROM PYTHON.ORG AND CHECK "ADD PYTHON.EXE TO PATH". & pause & exit /b 1 )
    choice /c YN /m "INSTALL PYTHON 3.15 WITH WINGET NOW"
    if errorlevel 2 exit /b 1
    winget install --id Python.Python.3.15 -e
    echo CLOSE THIS WINDOW AND START BUILD.BAT AGAIN.
    pause
    exit /b 0
  )
  set "PY=python"
)
%PY% tools\builder.py %*
