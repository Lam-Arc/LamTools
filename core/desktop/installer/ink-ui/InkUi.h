#pragma once
#include <windows.h>
extern "C" {
typedef void (__stdcall *InkAction)(int action);
// page 1 ready, 2 progress, 3 finished; percent -1 means unknown.
// flags: 1 update; 2 change directory; 4 details; 8 options; 16 explicit light; 32 explicit dark.
// Default theme follows Windows. Explicit theme follows Inno wizard style. All strings UTF-16, copied.
BOOL __stdcall InkAttach(HWND owner, InkAction callback);
BOOL __stdcall InkShow(int page,int percent,int flags,LPCWSTR version,LPCWSTR dir,LPCWSTR title,LPCWSTR status,LPCWSTR primaryCaption);
void __stdcall InkHide();
void __stdcall InkDetach();
}
