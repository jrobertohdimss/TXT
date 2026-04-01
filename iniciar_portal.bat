@echo off
cd /d "C:\Users\jose.hernandezdia\Documents\Supervicion Personal\movimientos plantilla\txt"
call "C:\Users\jose.hernandezdia\Documents\Supervicion Personal\movimientos plantilla\.venv\Scripts\activate.bat"
uvicorn app_micros:app --host 0.0.0.0 --port 8022
