#![cfg(windows)]
// user:“这个bug也修一下”+(开发启动器指定 UI 目录时，Browser 仍须创建自己的合成页，而非与 UI 抢同一份目录)。
#[path = "../src/webview_profile.rs"]
mod webview_profile;

use std::{path::Path, sync::mpsc};
use webview2_com::{Microsoft::Web::WebView2::Win32::*, *};
use windows::{
    core::{w, Interface, HSTRING, PCWSTR, PWSTR},
    Win32::{
        Foundation::HWND,
        System::Com::{CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED},
        UI::WindowsAndMessaging::{CreateWindowExW, DestroyWindow, WS_OVERLAPPEDWINDOW},
    },
};

fn environment(dir: &Path, args: &str) -> ICoreWebView2Environment {
    let options = CoreWebView2EnvironmentOptions::default();
    unsafe { options.set_additional_browser_arguments(args.into()) };
    let options: ICoreWebView2EnvironmentOptions = options.into();
    let (tx, rx) = mpsc::channel();
    let callback =
        CreateCoreWebView2EnvironmentCompletedHandler::create(Box::new(move |hr, env| {
            let _ = tx.send(hr.map(|_| env));
            Ok(())
        }));
    unsafe {
        CreateCoreWebView2EnvironmentWithOptions(
            PCWSTR::null(),
            &HSTRING::from(dir.as_os_str()),
            &options,
            &callback,
        )
        .unwrap()
    };
    wait_with_pump(rx).unwrap().unwrap().unwrap()
}

fn shell(env: &ICoreWebView2Environment, hwnd: HWND) -> ICoreWebView2Controller {
    let (tx, rx) = mpsc::channel();
    let handler =
        CreateCoreWebView2ControllerCompletedHandler::create(Box::new(move |hr, ctrl| {
            let _ = tx.send(hr.map(|_| ctrl));
            Ok(())
        }));
    unsafe { env.CreateCoreWebView2Controller(hwnd, &handler).unwrap() };
    wait_with_pump(rx).unwrap().unwrap().unwrap()
}

fn actual_folder(env: &ICoreWebView2Environment) -> std::path::PathBuf {
    let mut value = PWSTR::null();
    unsafe {
        env.cast::<ICoreWebView2Environment7>()
            .unwrap()
            .UserDataFolder(&mut value)
            .unwrap()
    };
    take_pwstr(value).into()
}

// 独立 integration test 进程；仅创建隐藏窗口与临时资料目录，不触碰已打开的应用。
#[test]
fn dev_override_keeps_shell_and_browser_independent() {
    let root = std::env::temp_dir().join(format!(
        "sunday-webview2-{}-{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    let ui = root.join("shell");
    let fallback = root.join("app_data");
    assert_eq!(webview_profile::browser_root(&fallback), fallback);
    std::env::set_var("WEBVIEW2_USER_DATA_FOLDER", &ui);
    unsafe { CoInitializeEx(None, COINIT_APARTMENTTHREADED).ok().unwrap() };
    let hwnd = unsafe {
        CreateWindowExW(
            Default::default(),
            w!("STATIC"),
            w!("Sunday Browser Regression"),
            WS_OVERLAPPEDWINDOW,
            0,
            0,
            480,
            320,
            None,
            None,
            None,
            None,
        )
    }
    .unwrap();
    {
        let shell_args = "--disable-backgrounding-occluded-windows --disable-renderer-backgrounding --disable-background-timer-throttling --disable-backgrounding-tabs";
        let first = environment(&root.join("tauri-default"), shell_args);
        let main_controller = shell(&first, hwnd);
        assert_eq!(actual_folder(&first), ui);
        webview_profile::after_main_window();
        let site = webview_profile::browser_root(&fallback).join("webview2/browser");
        let browser = environment(
            &site,
            "--disable-features=msSmartScreenProtection --disable-quic",
        );
        let (tx, rx) = mpsc::channel();
        let callback = CreateCoreWebView2CompositionControllerCompletedHandler::create(Box::new(
            move |hr, ctrl| {
                let _ = tx.send(hr.map(|_| ctrl));
                Ok(())
            },
        ));
        unsafe {
            browser
                .cast::<ICoreWebView2Environment3>()
                .unwrap()
                .CreateCoreWebView2CompositionController(hwnd, &callback)
                .unwrap()
        };
        let composition = wait_with_pump(rx)
            .unwrap()
            .expect("Browser must not reuse the shell environment")
            .unwrap();
        assert_eq!(actual_folder(&browser), site);
        assert_ne!(actual_folder(&browser), ui);
        let controller = composition.cast::<ICoreWebView2Controller>().unwrap();
        let core = unsafe { controller.CoreWebView2().unwrap() };
        let (tx, rx) = mpsc::channel();
        let loaded = NavigationCompletedEventHandler::create(Box::new(move |_, args| {
            let mut ok = Default::default();
            if let Some(args) = args {
                unsafe {
                    args.IsSuccess(&mut ok)?;
                }
            }
            let _ = tx.send(ok.as_bool());
            Ok(())
        }));
        let mut token = 0;
        unsafe {
            core.add_NavigationCompleted(&loaded, &mut token).unwrap();
            core.NavigateToString(&HSTRING::from(
                "<title>Sunday Browser</title><p>搜索结果</p>",
            ))
            .unwrap();
        }
        assert!(wait_with_pump(rx).unwrap());
        let mut title = PWSTR::null();
        unsafe { core.DocumentTitle(&mut title).unwrap() };
        assert_eq!(take_pwstr(title), "Sunday Browser");
        let reopened = environment(webview_profile::shell_directory().unwrap(), shell_args);
        let second = shell(&reopened, hwnd);
        assert_eq!(actual_folder(&reopened), ui);
        unsafe {
            core.remove_NavigationCompleted(token).unwrap();
            second.Close().unwrap();
            controller.Close().unwrap();
            main_controller.Close().unwrap();
        }
    }
    unsafe {
        DestroyWindow(hwnd).unwrap();
        CoUninitialize();
    }
    // WebView2 在最后一个控制器关闭后异步退出，仍在占用时由系统临时目录回收。
    if let (Ok(dir), Ok(temp)) = (root.canonicalize(), std::env::temp_dir().canonicalize()) {
        if dir.parent() == Some(temp.as_path()) && dir.file_name() == root.file_name() {
            let _ = std::fs::remove_dir_all(dir);
        }
    }
}
