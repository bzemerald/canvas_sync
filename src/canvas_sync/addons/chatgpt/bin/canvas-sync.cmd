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
rem (The program, then its arguments, a line each. A line goes to :line in a variable, not as
rem its argument: call reads what it's given a second time, and a percent sign or a caret in a
rem path wouldn't survive.)
if exist "%home%\mcp-command.txt" for /f "usebackq delims=" %%L in ("%home%\mcp-command.txt") do (
  set "next=%%L"
  call :line
)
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
rem (Each argument within its own quotes, so an ampersand or a parenthesis in it is only text.)
if not defined program (set "program=%next%") else (set args=%args% "%next%")
exit /b 0
