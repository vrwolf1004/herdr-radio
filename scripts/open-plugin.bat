@echo off
rem Pick where the plugin runs, then run it.
rem   1) tui here      : run the radio menu (src/extend/radio.py menu, herdr-plugin.toml menu pane) in this cmd window.
rem                      Refuses to start when a radio menu process is already running.
rem   2) app window    : open this plugin's mod as a draggable window (mod.open)
rem   3) app here      : under verification. Shows a warning, then opens the app in a pane (right or down)
rem The plugin name is taken from this script's folder (the plugin repo), so the script works in any plugin.

echo   1) tui here
echo   2) app window
echo   3) app here (under verification)
for %%I in ("%~dp0..") do set "PLUGIN=%%~nxI"
set "CHOICE="
set /p "CHOICE=Choose (number): "

if "%CHOICE%"=="1" goto tui
if "%CHOICE%"=="2" goto window
if "%CHOICE%"=="3" goto apphere
echo unknown choice: %CHOICE%
exit /b 1

:tui
call :count_menu
if not "%MENU_COUNT%"=="0" (
    echo radio menu is already running ^(%MENU_COUNT% process^). Not starting a second one.
    exit /b 1
)
rem The command comes from the menu pane's command in herdr-plugin.toml (src/extend/radio.py menu)
pushd "%~dp0.."
python -X utf8 "src/extend/radio.py" menu
popd
call :count_menu
if not "%MENU_COUNT%"=="0" echo WARNING: %MENU_COUNT% radio menu process still running after exit. Stop it in Task Manager.
exit /b

:count_menu
rem Counts python.exe processes whose command line runs radio.py menu. Empty output keeps the count at 0.
set "MENU_COUNT=0"
for /f "usebackq delims=" %%N in (`powershell -NoProfile -Command "@(Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'radio\.py.* menu' }).Count"`) do set "MENU_COUNT=%%N"
exit /b

:window
herdr-app do mod.open --name "%PLUGIN%"
exit /b

:apphere
echo WARNING: app here is under verification. It may not work as expected.
echo   1) right
echo   2) down
set "SIDE="
set /p "SIDE=Place (number): "
if "%SIDE%"=="1" set "DIRECTION=right"
if "%SIDE%"=="2" set "DIRECTION=down"
if not defined DIRECTION (
    echo unknown place: %SIDE%
    exit /b 1
)
herdr-app do pane.split --direction %DIRECTION% --mod "%PLUGIN%"
exit /b
