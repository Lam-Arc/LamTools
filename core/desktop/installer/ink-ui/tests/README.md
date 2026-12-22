# Sunday native installer UI: lifecycle regression

Run in Windows PowerShell from a fresh checkout with the installer build prerequisites (Visual Studio Build Tools and the x86/x64 C++ toolset):

```powershell
powershell -NoProfile -File core/desktop/installer/ink-ui/tests/run.ps1
```

Optionally pass `-VcVars32 <path-to-vcvars32.bat>` if Visual Studio discovery isn't suitable, and `-KeepArtifacts` to retain the compiled DLL/test executable. Compilation uses the same x86 DLL build script as the installer. The executable starts with no pre-existing UI, creates real Win32 windows on its own private desktop and never activates that desktop. It tests hidden→visible and visible→hidden owner transitions, preservation of host enabled state and native frame/children, native button/close dispatch (including the stationary close button and separate keyboard-accessible progress cancel), progress and finish states, and detaching while the overlay is active. No installer transaction, screenshots, system settings changes, or user desktop interaction are involved. The program exits nonzero on failure; failed artifacts remain available in a uniquely named temporary directory.

The regression is deliberately about the native component's lifecycle, not a substitute for running the real Inno Setup install/update package.
