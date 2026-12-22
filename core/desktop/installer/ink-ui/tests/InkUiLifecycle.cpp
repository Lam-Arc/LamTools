// Regression: the host can first be shown after InkShow, or hidden/disabled
// while our frame is active. Our paint layer must not take ownership of that state.
#define UNICODE
#define _UNICODE
#define WIN32_LEAN_AND_MEAN
#include "../InkUi.h"
#include <cstdio>
#include <cwchar>

namespace {
constexpr wchar_t kOwnerClass[]=L"SundayInkUiLifecycleOwner";
constexpr wchar_t kCanvasClass[]=L"SundayInstallerInkCanvas";
constexpr LONG_PTR LifecycleBits=WS_VISIBLE|WS_DISABLED|WS_MINIMIZE|WS_MAXIMIZE;
int lastAction=-1,actionCount=0;
void __stdcall onAction(int action){lastAction=action;++actionCount;}
LRESULT CALLBACK ownerProc(HWND w,UINT message,WPARAM a,LPARAM b){
 return DefWindowProcW(w,message,a,b);
}
void pump(){
 MSG msg{};
 while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)){
   TranslateMessage(&msg);DispatchMessageW(&msg);
 }
}
bool hasVisibleStyle(HWND w){return (GetWindowLongPtrW(w,GWL_STYLE)&WS_VISIBLE)!=0;}
bool click(HWND canvas,int action,int callbackAction=-1){
 HWND button=GetDlgItem(canvas,4100+action);
 if(!button||!IsWindowVisible(button)||!IsWindowEnabled(button))return false;
 wchar_t type[16]{};GetClassNameW(button,type,16);
 if(_wcsicmp(type,L"Button")!=0)return false;
 lastAction=-1;int before=actionCount;
 SendMessageW(button,BM_CLICK,0,0);
 return lastAction==(callbackAction==-1?action:callbackAction)&&actionCount==before+1;
}
bool buttonName(HWND canvas,int action,const wchar_t* expected){
 HWND button=GetDlgItem(canvas,4100+action);wchar_t actual[80]{};
 GetWindowTextW(button,actual,80);
 return wcscmp(actual,expected)==0;
}
bool keyActivate(HWND canvas,int action,int callbackAction){
 HWND button=GetDlgItem(canvas,4100+action);
 if(!button||!IsWindowVisible(button)||!IsWindowEnabled(button))return false;
 lastAction=-1;int before=actionCount;
 SendMessageW(button,WM_KEYDOWN,VK_RETURN,0);
 SendMessageW(button,WM_KEYUP,VK_RETURN,0);
 return lastAction==callbackAction&&actionCount==before+1;
}
#define CHECK(condition) do { if(!(condition)){std::fprintf(stderr,"FAIL: %s (line %d)\n",#condition,__LINE__);return false;} }while(0)

bool verify(const wchar_t* dllPath){
 HMODULE dll=LoadLibraryW(dllPath);CHECK(dll);
 auto attach=reinterpret_cast<decltype(&InkAttach)>(GetProcAddress(dll,"InkAttach"));
 auto show=reinterpret_cast<decltype(&InkShow)>(GetProcAddress(dll,"InkShow"));
 auto hide=reinterpret_cast<decltype(&InkHide)>(GetProcAddress(dll,"InkHide"));
 auto detach=reinterpret_cast<decltype(&InkDetach)>(GetProcAddress(dll,"InkDetach"));
 CHECK(attach&&show&&hide&&detach);
 HINSTANCE me=GetModuleHandleW(nullptr);
 WNDCLASSEXW wc{sizeof wc};wc.hInstance=me;wc.lpfnWndProc=ownerProc;wc.lpszClassName=kOwnerClass;
 CHECK(RegisterClassExW(&wc));
 HWND owner=CreateWindowExW(WS_EX_DLGMODALFRAME,kOwnerClass,L"Lifecycle regression",
   WS_OVERLAPPED|WS_SYSMENU|WS_CAPTION,120,120,700,500,nullptr,nullptr,me,nullptr);
 CHECK(owner);
 HWND original=CreateWindowW(L"BUTTON",L"Native navigation",WS_VISIBLE|WS_CHILD|WS_TABSTOP,
   200,100,130,30,owner,nullptr,me,nullptr);
 CHECK(original&&hasVisibleStyle(original)&&!IsWindowVisible(owner));
 RECT initial{};GetWindowRect(owner,&initial);
 const LONG_PTR oldStyle=GetWindowLongPtrW(owner,GWL_STYLE);
 const LONG_PTR oldEx=GetWindowLongPtrW(owner,GWL_EXSTYLE);
 auto ready=[&](){
  return show(1,-1,2|8|16,L"0.4.4",L"C:\\Example\\Sunday",L"准备安装",L"Windows",L"开始安装");
 };
 auto findCanvas=[&](){return FindWindowExW(owner,nullptr,kCanvasClass,nullptr);};
 auto originalStyle=[&](){
  RECT actual{};GetWindowRect(owner,&actual);
  return (GetWindowLongPtrW(owner,GWL_STYLE)&~LifecycleBits)==(oldStyle&~LifecycleBits)&&
    GetWindowLongPtrW(owner,GWL_EXSTYLE)==oldEx&&EqualRect(&actual,&initial)&&hasVisibleStyle(original);
 };
 CHECK(attach(owner,onAction));
 // Inno initializes its pages before making the parent window visible.
 CHECK(ready());
 auto canvas=findCanvas();CHECK(canvas && !IsWindowVisible(owner) && !hasVisibleStyle(original));
 ShowWindow(owner,SW_SHOWNA);pump();
 CHECK(IsWindowVisible(owner)&&IsWindowVisible(canvas));
 CHECK(click(canvas,1));CHECK(click(canvas,2));CHECK(click(canvas,5));CHECK(click(canvas,4));
 RECT readyClose{};GetWindowRect(GetDlgItem(canvas,4104),&readyClose);
 CHECK(buttonName(canvas,4,L"关闭"));CHECK(!IsWindowVisible(GetDlgItem(canvas,4107)));

 // A real progress callback reuses the same canvas and changes available actions.
 CHECK(show(2,64,4|16,L"0.4.4",L"C:\\Example\\Sunday",L"正在安装",L"写入文件",L""));
 pump();CHECK(findCanvas()==canvas);
 CHECK(!IsWindowVisible(GetDlgItem(canvas,4101)));
 CHECK(click(canvas,3));CHECK(click(canvas,4));CHECK(click(canvas,7,4));
 CHECK(keyActivate(canvas,4,4));CHECK(keyActivate(canvas,7,4));
 HWND details=GetDlgItem(canvas,4103),bottomCancel=GetDlgItem(canvas,4107),topClose=GetDlgItem(canvas,4104);
 SetFocus(details);CHECK(GetFocus()==details);
 SendMessageW(details,WM_KEYDOWN,VK_TAB,0);CHECK(GetFocus()==bottomCancel);
 SendMessageW(bottomCancel,WM_KEYDOWN,VK_TAB,0);CHECK(GetFocus()==topClose);
 SendMessageW(topClose,WM_KEYDOWN,VK_TAB,0);CHECK(GetFocus()==details);
 CHECK(buttonName(canvas,4,L"关闭"));CHECK(buttonName(canvas,7,L"取消"));
 RECT progressClose{};GetWindowRect(GetDlgItem(canvas,4104),&progressClose);CHECK(EqualRect(&readyClose,&progressClose));
 CHECK(show(3,100,16,L"0.4.4",L"C:\\Example\\Sunday",L"安装完成",L"已准备就绪",L"打开 sunday"));
 pump();CHECK(click(canvas,1));
 RECT completedClose{};GetWindowRect(GetDlgItem(canvas,4104),&completedClose);CHECK(EqualRect(&readyClose,&completedClose));CHECK(!IsWindowVisible(GetDlgItem(canvas,4107)));
 std::puts("PASS: fixed top close and independent progress cancel expose distinct names, handle mouse click and Enter through the same callback.");
 CHECK(!hasVisibleStyle(original));
 // A dialog or engine can temporarily disable the parent. Do not re-enable it.
 EnableWindow(owner,FALSE);
 hide();pump();
 CHECK(IsWindowVisible(owner));CHECK(!IsWindowEnabled(owner));CHECK(originalStyle());
 CHECK(!IsWindowVisible(canvas));
 std::puts("PASS: initially hidden host becomes visible; native frame and child restored without changing host visibility/enabled state.");

 // Re-enter with a visible host, then let the host itself hide. InkHide
 // must not resurrect a window either.
 EnableWindow(owner,TRUE);
 CHECK(ready());pump();CHECK(IsWindowVisible(owner)&&IsWindowVisible(canvas));
 ShowWindow(owner,SW_HIDE);
 hide();pump();
 CHECK(!IsWindowVisible(owner));CHECK(IsWindowEnabled(owner));CHECK(originalStyle());
 std::puts("PASS: visible host hidden by its own lifecycle stays hidden after InkHide.");

 // Detaching while active also restores the original host, and destroys
 // only the overlay.
 ShowWindow(owner,SW_SHOWNA);CHECK(ready());pump();
 lastAction=-1;int before=actionCount;
 SendMessageW(owner,WM_CLOSE,0,0);
 CHECK(lastAction==4&&actionCount==before+1&&IsWindow(owner));
 detach();pump();
 CHECK(!IsWindow(canvas));CHECK(IsWindowVisible(owner));CHECK(originalStyle());
 std::puts("PASS: native button dispatch, native close dispatch, progress/finished actions and active detach.");

 DestroyWindow(owner);UnregisterClassW(kOwnerClass,me);FreeLibrary(dll);
 return true;
}
}

int wmain(int argc,wchar_t** argv){
 if(argc!=2){std::fprintf(stderr,"Usage: InkUiLifecycle.exe <absolute-path-to-SundayInkUi.dll>\n");return 2;}
 // The process never calls SwitchDesktop. These real Win32 windows exist only
 // on a new private desktop, so the user cannot see or lose focus to them.
 HDESK original=GetThreadDesktop(GetCurrentThreadId());
 wchar_t name[64]{};
 swprintf_s(name,L"SundayInkUiLifecycle-%lu",GetCurrentProcessId());
 HDESK isolated=CreateDesktopW(name,nullptr,nullptr,0,
   DESKTOP_CREATEWINDOW|DESKTOP_READOBJECTS|DESKTOP_WRITEOBJECTS|
   DESKTOP_ENUMERATE|DESKTOP_CREATEMENU,nullptr);
 if(!isolated||!SetThreadDesktop(isolated)){
  std::fprintf(stderr,"Unable to create private test desktop (Win32 %lu)\n",GetLastError());
  if(isolated)CloseDesktop(isolated);
  return 3;
 }
 SetProcessDPIAware();
 if(!verify(argv[1]))return 1;  // Process teardown releases resources on failure.
 if(!SetThreadDesktop(original)){std::fprintf(stderr,"Could not restore thread desktop\n");return 4;}
 CloseDesktop(isolated);
 return 0;
}
