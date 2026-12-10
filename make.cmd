@echo off
rem The targets of the Makefile for Windows: make setup, model, dev, test, experiment [scenario] [provider]
setlocal
cd /d "%~dp0"
set BIN=.venv\Scripts
if "%1"=="setup" goto setup
if "%1"=="model" goto model
if "%1"=="dev" goto dev
if "%1"=="test" goto test
if "%1"=="experiment" goto experiment
echo Use: make setup, make model, make dev, make test, make experiment [scenario] [provider]
exit /b 2

:setup
if not exist %BIN%\python.exe py -3.11 -m venv .venv || python -m venv .venv || exit /b 1
%BIN%\python -m pip install -q -e ".[dev]" || exit /b 1
%BIN%\theseus setup
exit /b %errorlevel%

:model
%BIN%\theseus setup --model
exit /b %errorlevel%

:dev
%BIN%\theseus serve
exit /b %errorlevel%

:test
%BIN%\ruff check . || exit /b 1
%BIN%\python -m pytest -q
exit /b %errorlevel%

:experiment
set SCENARIO=%2
set PROVIDER=%3
if "%SCENARIO%"=="" set SCENARIO=all
if "%PROVIDER%"=="" set PROVIDER=scripted
%BIN%\theseus run %SCENARIO% --provider %PROVIDER%
exit /b %errorlevel%
