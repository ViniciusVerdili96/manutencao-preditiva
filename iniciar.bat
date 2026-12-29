@echo off
rem Abre o monitor com o sensor real. O ESP32 pode ser conectado antes ou depois.
rem Se a placa conectada nao responder, o programa grava o firmware nela.
cd /d "%~dp0"
".venv\Scripts\python.exe" -m preditiva --auto-flash
if errorlevel 1 pause
