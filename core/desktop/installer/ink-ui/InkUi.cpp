// user: 进度条做成界面的一部分，初始状态显示版本号。
#define UNICODE
#define _UNICODE
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include "InkUi.h"
#include <commctrl.h>
#include <objidl.h>
#include <gdiplus.h>
#include <gdiplusheaders.h>
#include <dwmapi.h>
#include <algorithm>
#include <cmath>
#include <string>
#include <vector>
using namespace Gdiplus;

namespace {
constexpr int W=540,H=268;
constexpr LONG_PTR FrameStyleMask=WS_CAPTION|WS_THICKFRAME|WS_BORDER|WS_DLGFRAME|WS_MAXIMIZEBOX;
constexpr LONG_PTR FrameExMask=WS_EX_DLGMODALFRAME|WS_EX_CLIENTEDGE|WS_EX_WINDOWEDGE;
constexpr wchar_t kClass[]=L"SundayInstallerInkCanvas";
constexpr UINT_PTR kSubclass=0x53554E44;
constexpr int kActionFirst=4100; // 1..6 existing callback actions
constexpr int kCancelButton=7; // distinct native control, same cancel callback
HINSTANCE module;
ULONG_PTR gdip;
struct Palette {Color bg,fg,sub,num,button,buttonText,edge;};
const Palette Light={Color(0xFFF9F6F0),Color(0xFF2B262A),Color(0xFF645C62),Color(0xFF48363F),Color(0xFF30282C),Color(0xFFFFF8EF),Color(0xFFC9BFC0)};
const Palette LightInk={Color(0xFFE8BCCC),Color(0xFF342532),Color(0xFF573C4B),Color(0xFF73364E),Color(0xFF412D3B),Color(0xFFFFF1F1),Color(0xFFC9BFC0)};
const Palette Dark={Color(0xFF242229),Color(0xFFF2EBE7),Color(0xFFC0B9C1),Color(0xFFE9E2DD),Color(0xFFF2EBE7),Color(0xFF252229),Color(0xFF544A52)};
const Palette DarkInk={Color(0xFF593546),Color(0xFFFFEEE8),Color(0xFFE4CACE),Color(0xFFFFD4DF),Color(0xFFF3DDE4),Color(0xFF482D3D),Color(0xFF544A52)};
Color fromRGB(COLORREF c){return Color(255,GetRValue(c),GetGValue(c),GetBValue(c));}
struct State {
  HWND owner=nullptr,canvas=nullptr,tooltip=nullptr; InkAction callback=nullptr;
  HWND buttons[kCancelButton+1]{};
  bool visible=false,dark=false,contrast=false,dragging=false;
  int page=1,percent=-1,flags=0; UINT dpi=96;
  LONG_PTR oldStyle=0,oldEx=0; RECT oldRect{};
  POINT dragPos{}; RECT dragRect{};
  HRGN oldRegion=nullptr;
  std::vector<HWND> hidden;
  std::wstring version,dir,title,status,primary;
} s;
int px(float a){return MulDiv(static_cast<int>(std::lround(a*100)),static_cast<int>(s.dpi),9600);}
UINT dpiOf(HWND w){
  using Fn=UINT(WINAPI*)(HWND);
  auto f=reinterpret_cast<Fn>(GetProcAddress(GetModuleHandleW(L"user32.dll"),"GetDpiForWindow"));
  return f?std::max(96u,f(w)):96u;
}
void theme(){
  DWORD value=1,sz=sizeof value;
  RegGetValueW(HKEY_CURRENT_USER,L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",L"AppsUseLightTheme",RRF_RT_REG_DWORD,nullptr,&value,&sz);
  s.dark=(s.flags&16)?false:(s.flags&32)?true:value==0; HIGHCONTRASTW hc{sizeof hc};
  s.contrast=SystemParametersInfoW(SPI_GETHIGHCONTRAST,sizeof hc,&hc,0) && (hc.dwFlags&HCF_HIGHCONTRASTON);
}
Palette palette(bool ink){
  if(!s.contrast) return s.dark?(ink?DarkInk:Dark):(ink?LightInk:Light);
  auto bg=fromRGB(GetSysColor(ink?COLOR_HIGHLIGHT:COLOR_WINDOW));
  auto fg=fromRGB(GetSysColor(ink?COLOR_HIGHLIGHTTEXT:COLOR_WINDOWTEXT));
  return {bg,fg,fg,fg,fromRGB(GetSysColor(COLOR_BTNFACE)),fromRGB(GetSysColor(COLOR_BTNTEXT)),fg};
}
float fillX(){return s.page==3?float(W):s.page==2&&s.percent>=0?W*std::clamp(s.percent,0,100)/100.f:0.f;}
std::vector<PointF> cornerPoints(float x,float y,float w,float h,float radius){
  std::vector<PointF> v;
  radius=std::min(radius,std::min(w,h)*.5f);
  float cx[]={x+w-radius,x+w-radius,x+radius,x+radius};
  float cy[]={y+radius,y+h-radius,y+h-radius,y+radius};
  for(int i=0;i<4;i++) for(int j=0;j<=32;j++){
    double t=(i-1+j/32.0)*1.5707963267948966;
    auto q=[](double a){return std::copysign(std::sqrt(std::abs(a)),a);};
    v.emplace_back(cx[i]+radius*float(q(std::cos(t))),cy[i]+radius*float(q(std::sin(t))));
  }
  return v;
}
void shape(GraphicsPath& path,float x,float y,float w,float h,float radius){
 auto q=cornerPoints(x,y,w,h,radius); path.AddPolygon(q.data(),INT(q.size()));
}
void applyRegion(){
  auto q=cornerPoints(0,0,float(W),float(H),19);
  std::vector<POINT> pts;pts.reserve(q.size());
  for(auto a:q) pts.push_back({px(a.X),px(a.Y)});
  auto r=CreatePolygonRgn(pts.data(),LONG(pts.size()),WINDING);
  if(r&&!SetWindowRgn(s.owner,r,TRUE))DeleteObject(r);
}
void line(Graphics&g,Color c,float x,float y,float x2,float y2,float width=1){
 Pen p(c,width); p.SetStartCap(LineCapRound);p.SetEndCap(LineCapRound);g.DrawLine(&p,x,y,x2,y2);
}
void rr(Graphics&g,Color c,float x,float y,float w,float h,float r){
 GraphicsPath p;shape(p,x,y,w,h,r);SolidBrush b(c);g.FillPath(&b,&p);
}
void drawText(Graphics&g,const std::wstring& str,const wchar_t* face,float em,int style,Color c,
 float x,float y,float w,float h,StringAlignment align=StringAlignmentNear,bool ellip=false){
 if(str.empty())return;
 Font f(face,em,style,UnitPixel); SolidBrush b(c);StringFormat fmt(StringFormat::GenericTypographic());
 fmt.SetAlignment(align);fmt.SetLineAlignment(StringAlignmentCenter);
 fmt.SetFormatFlags(StringFormatFlagsNoWrap);
 fmt.SetTrimming(ellip?StringTrimmingEllipsisPath:StringTrimmingEllipsisCharacter);
 auto saved=g.Save();g.SetClip(RectF(x,y,w,h),CombineModeIntersect);g.DrawString(str.c_str(),INT(str.size()),&f,RectF(x,y,w,h),&fmt,&b);g.Restore(saved);
}
float measure(Graphics&g,const std::wstring&v,const wchar_t*face,float em,int style){
 Font f(face,em,style,UnitPixel);StringFormat fmt(StringFormat::GenericTypographic());RectF out;
 g.MeasureString(v.c_str(),INT(v.size()),&f,PointF(0,0),&fmt,&out);return out.Width;
}
const wchar_t* sans=L"Microsoft YaHei UI";
const wchar_t* serif=L"SimSun";
const wchar_t* figures=L"Times New Roman";
void drawInk(Graphics&g,Palette p){
 SolidBrush b(p.bg);auto smoothing=g.GetSmoothingMode();g.SetSmoothingMode(SmoothingModeNone);g.FillRectangle(&b,-1.f,-1.f,float(W+2),float(H+2));g.SetSmoothingMode(smoothing);
 drawText(g,L"sunday",L"Georgia",20,FontStyleBoldItalic,p.fg,28,14,110,31);
 drawText(g,s.title,serif,34,FontStyleRegular,p.fg,29,87,258,45);
 drawText(g,s.status,sans,13,FontStyleRegular,p.sub,30,139,264,29,StringAlignmentNear,true);
 if(s.page==1){
   float size=71;
   for(;size>28 && measure(g,s.version,figures,size,FontStyleRegular)>202;size-=2){}
   drawText(g,s.version,figures,size,FontStyleRegular,p.num,260,73,193,91,StringAlignmentFar);
   drawText(g,L"安装位置",sans,10.5f,FontStyleRegular,p.sub,30,194,100,19);
   float pathW=(s.flags&2)?240.f:330.f;
   drawText(g,s.dir,sans,13.5f,FontStyleRegular,p.fg,30,214,pathW,21,StringAlignmentNear,true);
 }else{
   auto n=s.page==3?L"100":s.percent>=0?std::to_wstring(s.percent):L"—";
   drawText(g,n,figures,100,FontStyleRegular,p.num,253,65,167,110,StringAlignmentFar);
   if(s.percent>=0||s.page==3)drawText(g,L"%",figures,27,FontStyleRegular,p.num,427,79,49,42);
 }
}
void paintCanvas(HDC dc){
 RECT rect{};GetClientRect(s.canvas,&rect);if(rect.right<=0||rect.bottom<=0)return;
 HDC mem=CreateCompatibleDC(dc);HBITMAP bitmap=CreateCompatibleBitmap(dc,rect.right,rect.bottom);auto old=SelectObject(mem,bitmap);
 {
 Graphics g(mem);g.SetSmoothingMode(SmoothingModeAntiAlias);
 g.SetTextRenderingHint(TextRenderingHintAntiAliasGridFit);
 g.ScaleTransform(rect.right/float(W),rect.bottom/float(H));
 auto normal=palette(false), ink=palette(true);g.Clear(normal.bg);drawInk(g,normal);
 auto f=fillX();if(f>0){auto save=g.Save();g.SetClip(RectF(0,0,f,float(H)));drawInk(g,ink);g.Restore(save);}
 GraphicsPath border;shape(border,.6f,.6f,W-1.2f,H-1.2f,19);
 Pen pen(normal.edge,.65f);g.DrawPath(&pen,&border);
 }
 BitBlt(dc,0,0,rect.right,rect.bottom,mem,0,0,SRCCOPY);
 SelectObject(mem,old);DeleteObject(bitmap);DeleteDC(mem);
}
void emit(int action){
 auto fn=s.callback;if(fn) fn(action==kCancelButton?4:action);
}
void forEachButton(auto fn){ for(int i=1;i<=kCancelButton;i++)if(s.buttons[i])fn(i,s.buttons[i]); }
void redraw(){
 if(!s.canvas)return;
 InvalidateRect(s.canvas,nullptr,FALSE);
 forEachButton([](int,HWND h){InvalidateRect(h,nullptr,FALSE);});
}
struct ButtonBox{int action,x,y,w,h;bool on;};
std::vector<ButtonBox> buttonBoxes(){
 bool ready=s.page==1,progress=s.page==2;
 int changeX=169;
 if(ready&&(s.flags&2)){
   HDC dc=GetDC(s.canvas);
   if(dc){Graphics g(dc);float textW=measure(g,s.dir,sans,13.5f,FontStyleRegular);changeX=std::clamp(int(std::ceil(36+textW)),169,278);ReleaseDC(s.canvas,dc);}
 }
 return {
  {1,383,201,126,35,!progress},
  {2,changeX,211,44,26,ready&&bool(s.flags&2)},
  {3,27,203,90,38,progress&&bool(s.flags&4)},
  {4,490,10,34,32,true},
  {5,ready?327:27,ready?205:203,55,34,ready&&bool(s.flags&8)},
  {kCancelButton,457,203,57,38,progress}
 };
}
void refreshTooltip(){
 if(!s.tooltip)return;
 TOOLINFOW ti{sizeof ti};
 ti.hwnd=s.canvas;ti.uFlags=TTF_SUBCLASS;ti.hinst=module;
 const struct {UINT_PTR id;int x,y,w,h;std::wstring* text;} items[]={
  {1,30,210,245,25,&s.dir},{2,260,70,205,95,&s.version},{3,30,137,255,31,&s.status}
 };
 for(const auto& item:items){
  ti.uId=item.id;SendMessageW(s.tooltip,TTM_DELTOOLW,0,reinterpret_cast<LPARAM>(&ti));
  if(s.page!=1 && item.id!=3)continue;
  if(item.text->empty())continue;
  ti.rect={px(float(item.x)),px(float(item.y)),px(float(item.x+item.w)),px(float(item.y+item.h))};
  ti.lpszText=item.text->data();
  SendMessageW(s.tooltip,TTM_ADDTOOLW,0,reinterpret_cast<LPARAM>(&ti));
 }
}
void place(){
 if(!s.canvas)return;
 HDC dc=GetDC(s.canvas);
 if(dc){ReleaseDC(s.canvas,dc);}
 for(auto b:buttonBoxes()){
  auto h=s.buttons[b.action]; if(!h)continue;
  SetWindowPos(h,nullptr,px(float(b.x)),px(float(b.y)),px(float(b.w)),px(float(b.h)),SWP_NOZORDER|SWP_NOACTIVATE| (b.on?SWP_SHOWWINDOW:SWP_HIDEWINDOW));
  EnableWindow(h,b.on);
 }
 if(!s.primary.empty())SetWindowTextW(s.buttons[1],s.primary.c_str());
 refreshTooltip();
}
void focusAction(int action){
 if(action>0 && IsWindowVisible(s.buttons[action]))SetFocus(s.buttons[action]);
 else SetFocus(s.canvas);
}
void cycle(HWND current,bool back){
 std::vector<HWND> order;
 // Reading order. Close is intentionally last.
 for(int action:{2,5,3,1,kCancelButton,4})if(s.buttons[action]&&IsWindowVisible(s.buttons[action])&&IsWindowEnabled(s.buttons[action]))order.push_back(s.buttons[action]);
 if(order.empty())return;
 auto p=std::find(order.begin(),order.end(),current);
 size_t n=p==order.end()?(back?order.size()-1:0):(size_t(p-order.begin())+(back?order.size()-1:1))%order.size();
 SetFocus(order[n]);
}
void paintButton(const DRAWITEMSTRUCT& d){
 int action=int(d.CtlID)-kActionFirst;RECT r=d.rcItem;
 HDC mem=CreateCompatibleDC(d.hDC);HBITMAP bmp=CreateCompatibleBitmap(d.hDC,r.right,r.bottom);auto old=SelectObject(mem,bmp);
 {
 POINT pt{};MapWindowPoints(d.hwndItem,s.canvas,&pt,1);
 float x=pt.x*96.f/s.dpi,w=r.right*96.f/s.dpi,h=r.bottom*96.f/s.dpi;
 Graphics g(mem);g.Clear(palette(false).bg);g.SetSmoothingMode(SmoothingModeAntiAlias);g.SetTextRenderingHint(TextRenderingHintAntiAliasGridFit);g.ScaleTransform(r.right/w,r.bottom/h);
 auto draw=[&](Palette p){
   SolidBrush bg(p.bg);auto smoothing=g.GetSmoothingMode();g.SetSmoothingMode(SmoothingModeNone);g.FillRectangle(&bg,-1.f,-1.f,w+2,h+2);g.SetSmoothingMode(smoothing);
   bool selected=(d.itemState&ODS_SELECTED)!=0,focused=(d.itemState&ODS_FOCUS)!=0;
   POINT cursor{};GetCursorPos(&cursor);ScreenToClient(d.hwndItem,&cursor);
   bool hover=PtInRect(&r,cursor)!=FALSE;
   if(action==1){
     Color fill=p.button;if(selected||hover){auto c=[](int k){return BYTE(std::clamp(k,0,255));};int n=(p.button.GetRed()>128?-1:1)*(selected?24:12);fill=Color(255,c(p.button.GetRed()+n),c(p.button.GetGreen()+n),c(p.button.GetBlue()+n));}
     rr(g,fill,0,0,w,h,12);
     auto caption=s.primary; float size=12.5f;
     if(measure(g,caption,sans,size,FontStyleBold)>w-36)size=11.f;
     drawText(g,caption,sans,size,FontStyleBold,p.buttonText,12,0,w-37,h);
     line(g,p.buttonText,w-23,h/2,w-10,h/2,1.25f);line(g,p.buttonText,w-15,h/2-4,w-10,h/2,1.25f);line(g,p.buttonText,w-10,h/2,w-15,h/2+4,1.25f);
   }else if(action==4){
     if(hover||selected)rr(g,Color(24,p.sub.GetRed(),p.sub.GetGreen(),p.sub.GetBlue()),3,3,w-6,h-6,7);
     line(g,p.sub,w/2-4,h/2-4,w/2+4,h/2+4,1.1f);line(g,p.sub,w/2-4,h/2+4,w/2+4,h/2-4,1.1f);
   }else{
     if(hover||selected)rr(g,Color(24,p.sub.GetRed(),p.sub.GetGreen(),p.sub.GetBlue()),0,3,w,h-6,7);
     const wchar_t* label=action==2?L"更改":action==3?L"查看详情":action==5?L"选项":L"取消";
     if(action==3){
       drawText(g,label,sans,12.5f,FontStyleRegular,p.sub,3,0,w-12,h);
       line(g,p.sub,63.f,h/2-3,67.f,h/2,1);line(g,p.sub,67.f,h/2,63.f,h/2+3,1);
     }else drawText(g,label,sans,12.5f,FontStyleRegular,p.sub,0,0,w,h,StringAlignmentCenter);
     if(action==2){line(g,p.sub,w-9,h/2-3,w-6,h/2,1);line(g,p.sub,w-6,h/2,w-9,h/2+3,1);}
   }
   if(focused && (SendMessageW(d.hwndItem,WM_QUERYUISTATE,0,0)&UISF_HIDEFOCUS)==0){
     GraphicsPath f;shape(f,1,1,w-2,h-2,static_cast<float>(action==1?11:7));Pen pFocus(action==1?p.buttonText:p.sub,1.15f);g.DrawPath(&pFocus,&f);
   }
 };
 draw(palette(false));float f=fillX()-float(x);
 if(f>0){auto save=g.Save();g.SetClip(RectF(0,0,std::min(f,w),h));draw(palette(true));g.Restore(save);}
 }
 BitBlt(d.hDC,0,0,r.right,r.bottom,mem,0,0,SRCCOPY);SelectObject(mem,old);DeleteObject(bmp);DeleteDC(mem);
}
LRESULT CALLBACK buttonProc(HWND h,UINT m,WPARAM w,LPARAM l,UINT_PTR,DWORD_PTR){
 if(m==WM_GETDLGCODE)return DefSubclassProc(h,m,w,l)|DLGC_WANTTAB|DLGC_WANTALLKEYS;
 if(m==WM_ERASEBKGND)return 1;
 if(m==WM_PAINT || m==WM_PRINTCLIENT || m==WM_PRINT){
   PAINTSTRUCT ps{};
   HDC dc=m==WM_PAINT?BeginPaint(h,&ps):reinterpret_cast<HDC>(w);
   DRAWITEMSTRUCT d{};d.CtlType=ODT_BUTTON;d.CtlID=GetDlgCtrlID(h);d.hwndItem=h;d.hDC=dc;GetClientRect(h,&d.rcItem);
   if(GetFocus()==h)d.itemState|=ODS_FOCUS;
   if(SendMessageW(h,BM_GETSTATE,0,0)&BST_PUSHED)d.itemState|=ODS_SELECTED;
   if(dc)paintButton(d);
   if(m==WM_PAINT)EndPaint(h,&ps);
   return 0;
 }
 if(m==WM_KEYDOWN){
  if(w==VK_TAB){SendMessageW(s.canvas,WM_CHANGEUISTATE,MAKEWPARAM(UIS_CLEAR,UISF_HIDEFOCUS),0);cycle(h,(GetKeyState(VK_SHIFT)&0x8000)!=0);return 0;}
  if(w==VK_ESCAPE){emit(4);return 0;}
  if(w==VK_RETURN){emit(GetDlgCtrlID(h)-kActionFirst);return 0;}
 }
 if(m==WM_LBUTTONDOWN)SendMessageW(s.canvas,WM_CHANGEUISTATE,MAKEWPARAM(UIS_SET,UISF_HIDEFOCUS),0);
 if(m==WM_MOUSEMOVE){TRACKMOUSEEVENT e{sizeof e,TME_LEAVE,h,0};TrackMouseEvent(&e);InvalidateRect(h,nullptr,FALSE);}
 if(m==WM_MOUSELEAVE||m==WM_SETFOCUS||m==WM_KILLFOCUS)InvalidateRect(h,nullptr,FALSE);
 return DefSubclassProc(h,m,w,l);
}
LRESULT CALLBACK canvasProc(HWND h,UINT m,WPARAM w,LPARAM l){
 switch(m){
 case WM_ERASEBKGND:return 1;
 case WM_PAINT:{PAINTSTRUCT p{};auto dc=BeginPaint(h,&p);paintCanvas(dc);EndPaint(h,&p);return 0;}
 case WM_PRINTCLIENT:paintCanvas(reinterpret_cast<HDC>(w));return 0;
 case WM_DRAWITEM:{auto d=reinterpret_cast<DRAWITEMSTRUCT*>(l);if(d&&d->CtlType==ODT_BUTTON){paintButton(*d);return TRUE;}break;}
 case WM_COMMAND:if(HIWORD(w)==BN_CLICKED && LOWORD(w)>kActionFirst&&LOWORD(w)<=kActionFirst+kCancelButton){emit(LOWORD(w)-kActionFirst);return 0;}break;
 case WM_GETDLGCODE:return DLGC_WANTTAB|DLGC_WANTALLKEYS;
 case WM_KEYDOWN:if(w==VK_TAB){SendMessageW(s.canvas,WM_CHANGEUISTATE,MAKEWPARAM(UIS_CLEAR,UISF_HIDEFOCUS),0);cycle(h,(GetKeyState(VK_SHIFT)&0x8000)!=0);return 0;}if(w==VK_ESCAPE){emit(4);return 0;}if(w==VK_RETURN&&s.page!=2){emit(1);return 0;}break;
 case WM_LBUTTONDOWN: if(HIWORD(l)<px(72)){
  SetCapture(h);s.dragging=true;GetCursorPos(&s.dragPos);GetWindowRect(s.owner,&s.dragRect);return 0;
 }break;
 case WM_MOUSEMOVE:if(s.dragging){POINT p;GetCursorPos(&p);SetWindowPos(s.owner,nullptr,s.dragRect.left+p.x-s.dragPos.x,s.dragRect.top+p.y-s.dragPos.y,0,0,SWP_NOZORDER|SWP_NOSIZE|SWP_NOACTIVATE);return 0;}break;
 case WM_LBUTTONUP:if(s.dragging){s.dragging=false;ReleaseCapture();return 0;}break;
 case WM_CAPTURECHANGED:s.dragging=false;break;
 }
 return DefWindowProcW(h,m,w,l);
}
void hideSiblings(){
 for(HWND h=GetWindow(s.owner,GW_CHILD);h;h=GetWindow(h,GW_HWNDNEXT)){
  if(h!=s.canvas&&(GetWindowLongPtrW(h,GWL_STYLE)&WS_VISIBLE)){
   if(std::find(s.hidden.begin(),s.hidden.end(),h)==s.hidden.end())s.hidden.push_back(h);
   ShowWindow(h,SW_HIDE);
  }
 }
}
void layoutOwner(bool centered){
 RECT r{};GetWindowRect(s.owner,&r);
 int w=px(W),h=px(H);int x=r.left,y=r.top;
 if(centered){x+=(r.right-r.left-w)/2;y+=(r.bottom-r.top-h)/2;}
 HMONITOR mon=MonitorFromWindow(s.owner,MONITOR_DEFAULTTONEAREST);MONITORINFO mi{sizeof mi};if(GetMonitorInfoW(mon,&mi)){
  x=std::clamp<int>(x,int(mi.rcWork.left),std::max<int>(mi.rcWork.left,mi.rcWork.right-w));y=std::clamp<int>(y,int(mi.rcWork.top),std::max<int>(mi.rcWork.top,mi.rcWork.bottom-h));
 }
 SetWindowPos(s.owner,nullptr,x,y,w,h,SWP_NOACTIVATE|SWP_NOZORDER|SWP_FRAMECHANGED);
 SetWindowPos(s.canvas,HWND_TOP,0,0,w,h,SWP_NOACTIVATE|SWP_SHOWWINDOW);applyRegion();place();
}
LRESULT CALLBACK ownerProc(HWND h,UINT m,WPARAM w,LPARAM l,UINT_PTR,DWORD_PTR){
 if(s.visible){
  if(m==WM_SETTINGCHANGE||m==WM_THEMECHANGED||m==WM_SYSCOLORCHANGE){theme();redraw();}
  if(m==WM_DPICHANGED){
    s.dpi=LOWORD(w);auto* r=reinterpret_cast<const RECT*>(l);
    if(r)SetWindowPos(h,nullptr,r->left,r->top,px(W),px(H),SWP_NOZORDER|SWP_NOACTIVATE);
    auto result=DefSubclassProc(h,m,w,l);layoutOwner(false);return result;
  }
  if(m==WM_SIZE && w!=SIZE_MINIMIZED){RECT r;GetClientRect(h,&r);SetWindowPos(s.canvas,HWND_TOP,0,0,r.right,r.bottom,SWP_NOACTIVATE);}
  if(m==WM_CLOSE){emit(4);return 0;}
  if(m==WM_KEYDOWN&&w==VK_ESCAPE){emit(4);return 0;}
 }
 if(m==WM_NCDESTROY){RemoveWindowSubclass(h,ownerProc,kSubclass);s.owner=nullptr;s.canvas=nullptr;s.visible=false;}
 return DefSubclassProc(h,m,w,l);
}
}
extern "C" BOOL WINAPI DllMain(HINSTANCE instance,DWORD reason,LPVOID){
 if(reason==DLL_PROCESS_ATTACH){module=instance;DisableThreadLibraryCalls(instance);}
 return TRUE;
}
extern "C" BOOL __stdcall InkAttach(HWND owner,InkAction callback){
 if(!IsWindow(owner)||!callback||s.owner)return FALSE;
 GdiplusStartupInput init;if(GdiplusStartup(&gdip,&init,nullptr)!=Ok)return FALSE;
 INITCOMMONCONTROLSEX ic{sizeof ic,ICC_STANDARD_CLASSES};InitCommonControlsEx(&ic);
 WNDCLASSEXW wc{sizeof wc};wc.lpfnWndProc=canvasProc;wc.hInstance=module;wc.lpszClassName=kClass;wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
 if(!RegisterClassExW(&wc)&&GetLastError()!=ERROR_CLASS_ALREADY_EXISTS){GdiplusShutdown(gdip);gdip=0;return FALSE;}
 s.owner=owner;s.callback=callback;s.dpi=dpiOf(owner);
 s.canvas=CreateWindowExW(WS_EX_CONTROLPARENT,kClass,L"Sunday 安装程序",WS_CHILD|WS_CLIPCHILDREN|WS_CLIPSIBLINGS,0,0,1,1,owner,nullptr,module,nullptr);
 if(!s.canvas){InkDetach();return FALSE;}
 s.tooltip=CreateWindowExW(0,TOOLTIPS_CLASSW,nullptr,WS_POPUP|TTS_ALWAYSTIP|TTS_NOPREFIX,CW_USEDEFAULT,CW_USEDEFAULT,CW_USEDEFAULT,CW_USEDEFAULT,owner,nullptr,module,nullptr);if(s.tooltip)SendMessageW(s.tooltip,TTM_SETMAXTIPWIDTH,0,px(460));
 const wchar_t* labels[]={nullptr,L"开始安装",L"更改安装位置",L"查看详情",L"关闭",L"安装选项",L"最小化",L"取消"};
 for(int i=1;i<=kCancelButton;i++){
  s.buttons[i]=CreateWindowExW(0,L"BUTTON",labels[i],WS_CHILD|WS_TABSTOP|BS_OWNERDRAW,0,0,1,1,s.canvas,reinterpret_cast<HMENU>(kActionFirst+i),module,nullptr);
  if(!s.buttons[i]||!SetWindowSubclass(s.buttons[i],buttonProc,kSubclass,0)){InkDetach();return FALSE;}
 }
 if(!SetWindowSubclass(owner,ownerProc,kSubclass,0)){InkDetach();return FALSE;}
 return TRUE;
}
extern "C" BOOL __stdcall InkShow(int page,int percent,int flags,LPCWSTR version,LPCWSTR dir,LPCWSTR title,LPCWSTR status,LPCWSTR primaryCaption){
 if(!s.owner||!s.canvas||page<1||page>3)return FALSE;
 bool first=!s.visible,changed=s.page!=page;
 auto vers=version?version:L"",path=dir?dir:L"",header=title?title:L"",phase=status?status:L"",primary=primaryCaption?primaryCaption:L"";
 bool appearance=(s.flags&48)!=(flags&48),layout=changed||s.flags!=flags||s.dir!=path||s.version!=vers||s.primary!=primary;
 bool statusChanged=s.status!=phase;bool content=s.title!=header||statusChanged||s.percent!=percent;
 if(!first&&!layout&&!content)return TRUE;
 // Keep action and displayed strings from the engine; never infer an install outcome.
 s.page=page;s.percent=percent;s.flags=flags;
 if(s.version!=vers)s.version=vers;if(s.dir!=path)s.dir=path;if(s.title!=header)s.title=header;if(statusChanged)s.status=phase;if(s.primary!=primary)s.primary=primary;
 if(first||appearance)theme();
 if(first){
  GetWindowRect(s.owner,&s.oldRect);s.oldStyle=GetWindowLongPtrW(s.owner,GWL_STYLE);s.oldEx=GetWindowLongPtrW(s.owner,GWL_EXSTYLE);
  s.oldRegion=CreateRectRgn(0,0,0,0);if(GetWindowRgn(s.owner,s.oldRegion)==ERROR){DeleteObject(s.oldRegion);s.oldRegion=nullptr;}
  s.dpi=dpiOf(s.owner);
  s.visible=true;
  SetWindowLongPtrW(s.owner,GWL_STYLE,GetWindowLongPtrW(s.owner,GWL_STYLE)&~FrameStyleMask);
  SetWindowLongPtrW(s.owner,GWL_EXSTYLE,GetWindowLongPtrW(s.owner,GWL_EXSTYLE)&~FrameExMask);
  hideSiblings();layoutOwner(true);
 }else{
  if(layout){hideSiblings();place();}else if(statusChanged)refreshTooltip();
 }
 redraw();
 if(first||changed){SendMessageW(s.canvas,WM_CHANGEUISTATE,MAKEWPARAM(UIS_SET,UISF_HIDEFOCUS),0);focusAction(page!=2?1:0);}
 return TRUE;
}
extern "C" void __stdcall InkHide(){
 if(!s.visible||!s.owner)return;
 s.visible=false;if(s.tooltip)SendMessageW(s.tooltip,TTM_POP,0,0);ShowWindow(s.canvas,SW_HIDE);
 // Only restore frame bits we removed. The host may have become visible, enabled or minimized after InkShow; its lifecycle belongs to Inno.
 SetWindowLongPtrW(s.owner,GWL_STYLE,(GetWindowLongPtrW(s.owner,GWL_STYLE)&~FrameStyleMask)|(s.oldStyle&FrameStyleMask));
 SetWindowLongPtrW(s.owner,GWL_EXSTYLE,(GetWindowLongPtrW(s.owner,GWL_EXSTYLE)&~FrameExMask)|(s.oldEx&FrameExMask));
 if(s.oldRegion){if(!SetWindowRgn(s.owner,s.oldRegion,TRUE))DeleteObject(s.oldRegion);s.oldRegion=nullptr;}
 else SetWindowRgn(s.owner,nullptr,TRUE);
 auto r=s.oldRect;SetWindowPos(s.owner,nullptr,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOACTIVATE|SWP_NOZORDER|SWP_FRAMECHANGED);
 for(auto h:s.hidden)if(IsWindow(h)&&GetParent(h)==s.owner)ShowWindow(h,SW_SHOWNA);
 s.hidden.clear();InvalidateRect(s.owner,nullptr,TRUE);
}
extern "C" void __stdcall InkDetach(){
 InkHide();
 if(s.owner)RemoveWindowSubclass(s.owner,ownerProc,kSubclass);
 if(s.tooltip)DestroyWindow(s.tooltip);if(s.canvas)DestroyWindow(s.canvas);
 s=State{};
 UnregisterClassW(kClass,module);
 if(gdip){GdiplusShutdown(gdip);gdip=0;}
}
