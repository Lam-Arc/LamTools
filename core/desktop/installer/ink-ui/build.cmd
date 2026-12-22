@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Build-time tooling only. Setup loads this Win32 module with its own bitness;
rem the x64 application payload and the end user's installed runtimes are irrelevant.
if "%~2"=="" exit /b 2
call "%~1" >nul
if errorlevel 1 exit /b 1
pushd "%~2"
if errorlevel 1 exit /b 1
cl.exe /nologo /std:c++20 /utf-8 /W4 /EHsc /O2 /MT /LD /Brepro /FoInkUi.obj /FeSundayInkUi.dll "%~dp0InkUi.cpp" /link /MACHINE:X86 /DEF:"%~dp0InkUi.def" /IMPLIB:InkUi.lib gdiplus.lib comctl32.lib dwmapi.lib user32.lib gdi32.lib advapi32.lib
set "_result=%ERRORLEVEL%"
popd
exit /b %_result%
