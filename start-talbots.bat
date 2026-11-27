@echo off
title Tal Overlay - server Stockfish
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [x] venv mancante: esegui  uv venv .venv  &&  uv pip install --python .venv\Scripts\python.exe chess
  pause
  exit /b 1
)
echo [tal] avvio server su http://127.0.0.1:8188 ...
".venv\Scripts\python.exe" server\tal_server.py %*
pause
