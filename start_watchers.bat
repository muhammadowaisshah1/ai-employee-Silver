@echo off
echo ============================================================
echo  AI Employee Silver Tier — Starting All Processes
echo ============================================================
echo.

cd /d "D:\Digital_FTEs\Silver Tier"

REM --- File System Watcher (lightest — start first) ---
start "File Watcher" cmd /k "cd /d \"D:\Digital_FTEs\Silver Tier\" && python filesystem_watcher.py"
timeout /t 2 /nobreak >nul

REM --- Gmail Watcher ---
start "Gmail Watcher" cmd /k "cd /d \"D:\Digital_FTEs\Silver Tier\" && python gmail_watcher.py"
timeout /t 2 /nobreak >nul

REM --- WhatsApp Watcher (Playwright — needs extra init time) ---
start "WhatsApp Watcher" cmd /k "cd /d \"D:\Digital_FTEs\Silver Tier\" && python whatsapp_watcher.py"
timeout /t 4 /nobreak >nul

REM --- LinkedIn Watcher (Playwright — needs extra init time) ---
start "LinkedIn Watcher" cmd /k "cd /d \"D:\Digital_FTEs\Silver Tier\" && python linkedin_watcher.py"
timeout /t 4 /nobreak >nul

REM --- Orchestrator (master task processor) ---
start "Orchestrator" cmd /k "cd /d \"D:\Digital_FTEs\Silver Tier\" && python orchestrator.py"
timeout /t 2 /nobreak >nul

REM --- Approval Handler (HITL — must run alongside orchestrator) ---
start "Approval Handler" cmd /k "cd /d \"D:\Digital_FTEs\Silver Tier\" && python approval_handler.py"

echo.
echo All processes started in separate windows.
echo.
echo  Tip: To use PM2 instead (persistent, auto-restart on crash):
echo       pm2 start ecosystem.config.js
echo       pm2 save ^&^& pm2 startup
echo.
pause
