@echo off
setlocal EnableExtensions DisableDelayedExpansion
if "%~2"=="" exit /b 2
call "%~1" >nul
if errorlevel 1 exit /b 1
pushd "%~2"
if errorlevel 1 exit /b 1
cl.exe /nologo /std:c++20 /utf-8 /W4 /EHsc /O2 /MT /FoInkUiLifecycle.obj /FeInkUiLifecycle.exe "%~dp0InkUiLifecycle.cpp" /link /MACHINE:X86 user32.lib
set "_result=%ERRORLEVEL%"
popd
exit /b %_result%
