@echo off
rem The Canvas Sync plugin for ChatGPT (Windows): starts the app's own MCP server (canvas mcp).
rem Which app: the one that started last (it writes down where it is: assistants.py, point), else
rem where its installer puts it.
setlocal EnableExtensions DisableDelayedExpansion
chcp 65001 >nul 2>&1
set "home=%CANVAS_SYNC_HOME%"
if not defined home set "home=%USERPROFILE%\.config\canvas-sync"
set "program="
set "args="
rem (The program, then its arguments, a line each.)
if exist "%home%\mcp-command.txt" for /f "usebackq delims=" %%L in ("%home%\mcp-command.txt") do call :line "%%L"
if defined program if exist "%program%" goto run
set "args= mcp"
set "program=%LOCALAPPDATA%\Canvas Sync\backend\canvas.exe"
if exist "%program%" goto run
set "program=%ProgramFiles%\Canvas Sync\backend\canvas.exe"
if exist "%program%" goto run
echo Canvas Sync wasn't found on this computer. Install it (https://github.com/bzemerald/canvas_cli/releases) and open it once, then start a new conversation. 1>&2
exit /b 1

:run
"%program%"%args%
exit /b %errorlevel%

:line
if not defined program (set "program=%~1") else (set "args=%args% "%~1"")
exit /b 0
