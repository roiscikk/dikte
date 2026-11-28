@echo off
cd /d "%~dp0"
echo Dikte baslatiliyor... (Kapatmak icin bu pencereyi veya sag alttaki ikonu kapatin)
"%~dp0.venv\Scripts\python.exe" "%~dp0main.py"
pause
