@echo off
rem Builds dist\bo-extract.exe (one file, no Python needed on the target PC).
rem Run once on any Windows PC with Python 3.9+ installed.
setlocal
cd /d "%~dp0"
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt pyinstaller || goto :err
pyinstaller --onefile --console --name bo-extract --hidden-import bo_pdf --collect-submodules pypdf bo_extract.py || goto :err
echo.
echo Built dist\bo-extract.exe
echo Copy it into the folder that holds your SAP BO zip and PDFs, then double-click it or run: bo-extract
goto :eof
:err
echo Build failed.
exit /b 1
