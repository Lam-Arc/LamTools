use std::{ptr::null_mut, sync::OnceLock};
use windows_sys::Win32::{
    Foundation::{HWND, POINT, RECT},
    Graphics::Gdi::{
        CreatePolygonRgn, CreateRectRgn, DeleteObject, EqualRgn, GetWindowRgn, SetWindowRgn,
        WINDING,
    },
    UI::{
        HiDpi::GetDpiForWindow,
        WindowsAndMessaging::{GetWindowRect, IsIconic, IsZoomed},
    },
};

// Windows 11 provides DWM corner treatment. On Windows 10 Tao's undecorated
// shadow adds nonclient resize insets without actually rounding the window.
fn legacy_frame_for(major: u32, build: u32) -> bool {
    major == 10 && build < 22000
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum GlassEffect {
    Blur,
    Acrylic,
}

// window-vibrancy 0.6 documents Acrylic drag/resize lag on Win10 1903+
// and Win11 22000; Blur instead has a regression on Win11 22621.
// Keep the same native glass material on newer releases.
fn glass_effect_for(major: u32, build: u32) -> Option<GlassEffect> {
    if major != 10 || build < 17763 {
        return None;
    }
    Some(if build <= 22000 {
        GlassEffect::Blur
    } else {
        GlassEffect::Acrylic
    })
}

pub fn glass_effect() -> Option<GlassEffect> {
    let version = windows_version::OsVersion::current();
    glass_effect_for(version.major, version.build)
}

pub fn legacy_frame() -> bool {
    static LEGACY: OnceLock<bool> = OnceLock::new();
    *LEGACY.get_or_init(|| {
        let version = windows_version::OsVersion::current();
        legacy_frame_for(version.major, version.build)
    })
}

// A quarter superellipse (exponent 4) joins the straight sides with zero
// curvature at the endpoints; rasterize at native DPI, without stretching
// the corners when the window changes aspect ratio.
fn rounded_polygon(width: i32, height: i32, dpi: u32) -> Vec<POINT> {
    let radius = (12.0 * f64::from(dpi.max(96)) / 96.0).min(f64::from(width.min(height)) / 2.0);
    let centers = [
        (f64::from(width) - radius, radius),
        (f64::from(width) - radius, f64::from(height) - radius),
        (radius, f64::from(height) - radius),
        (radius, radius),
    ];
    let mut points: Vec<POINT> = Vec::with_capacity(100);
    for (corner, (cx, cy)) in centers.into_iter().enumerate() {
        for step in 0..=24 {
            let theta =
                (corner as f64 - 1.0 + f64::from(step) / 24.0) * std::f64::consts::FRAC_PI_2;
            let (sin, cos) = theta.sin_cos();
            let pt = POINT {
                x: (cx + radius * cos.signum() * cos.abs().sqrt()).round() as i32,
                y: (cy + radius * sin.signum() * sin.abs().sqrt()).round() as i32,
            };
            if points
                .last()
                .is_none_or(|last| last.x != pt.x || last.y != pt.y)
            {
                points.push(pt);
            }
        }
    }
    points
}

// Only called on the window's event thread. No geometry change or focus.
// Maximized/fullscreen surfaces must occupy the entire available area.
pub fn apply(hwnd: HWND, fullscreen: bool) -> bool {
    if !legacy_frame() {
        return true;
    }
    apply_legacy_frame(hwnd, fullscreen)
}

fn apply_legacy_frame(hwnd: HWND, fullscreen: bool) -> bool {
    unsafe {
        if hwnd.is_null() || IsIconic(hwnd) != 0 {
            return true;
        }
        let current = CreateRectRgn(0, 0, 0, 0);
        if current.is_null() {
            return false;
        }
        let has_region = GetWindowRgn(hwnd, current) != 0;
        if fullscreen || IsZoomed(hwnd) != 0 {
            DeleteObject(current);
            return !has_region || SetWindowRgn(hwnd, null_mut(), 1) != 0;
        }
        let mut rect: RECT = std::mem::zeroed();
        if GetWindowRect(hwnd, &mut rect) == 0 {
            DeleteObject(current);
            return false;
        }
        let (width, height) = (rect.right - rect.left, rect.bottom - rect.top);
        if width <= 0 || height <= 0 {
            DeleteObject(current);
            return true;
        }
        let points = rounded_polygon(width, height, GetDpiForWindow(hwnd));
        let region = CreatePolygonRgn(points.as_ptr(), points.len() as i32, WINDING);
        if region.is_null() {
            DeleteObject(current);
            return false;
        }
        let unchanged = has_region && EqualRgn(current, region) != 0;
        DeleteObject(current);
        if unchanged {
            DeleteObject(region);
            return true;
        }
        // Win32 owns the region after SetWindowRgn succeeds.
        if SetWindowRgn(hwnd, region, 1) == 0 {
            DeleteObject(region);
            return false;
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use windows_sys::Win32::{
        Graphics::Gdi::PtInRegion,
        UI::WindowsAndMessaging::{
            CreateWindowExW, DestroyWindow, SetWindowPos, SWP_NOACTIVATE, SWP_NOZORDER, WS_POPUP,
        },
    };

    #[test]
    fn windows_version_boundary() {
        assert!(legacy_frame_for(10, 19045));
        assert!(!legacy_frame_for(10, 22000));
        assert!(!legacy_frame_for(10, 26100));
        assert!(!legacy_frame_for(6, 9600));
    }

    #[test]
    fn glass_effect_avoids_known_os_drag_regressions() {
        assert_eq!(glass_effect_for(10, 17134), None);
        for build in [17763, 18362, 19041, 19045, 22000] {
            assert_eq!(glass_effect_for(10, build), Some(GlassEffect::Blur));
        }
        for build in [22621, 22631, 26100] {
            assert_eq!(glass_effect_for(10, build), Some(GlassEffect::Acrylic));
        }
    }

    #[test]
    fn native_region_geometry_for_multiple_dpis() {
        for dpi in [96, 120, 144, 192] {
            let points = rounded_polygon(800, 600, dpi);
            unsafe {
                let region = CreatePolygonRgn(points.as_ptr(), points.len() as i32, WINDING);
                assert!(!region.is_null());
                for (x, y) in [(0, 0), (799, 0), (0, 599), (799, 599)] {
                    assert_eq!(PtInRegion(region, x, y), 0);
                }
                for (x, y) in [(400, 0), (0, 300), (799, 300), (400, 599), (400, 300)] {
                    assert_ne!(PtInRegion(region, x, y), 0);
                }
                DeleteObject(region);
            }
        }
    }

    #[test]
    fn hidden_window_resize_fullscreen_restore() {
        unsafe {
            let class: Vec<u16> = "STATIC\0".encode_utf16().collect();
            let hwnd = CreateWindowExW(
                0,
                class.as_ptr(),
                std::ptr::null(),
                WS_POPUP,
                0,
                0,
                800,
                600,
                null_mut(),
                null_mut(),
                null_mut(),
                std::ptr::null(),
            );
            assert!(!hwnd.is_null());
            let probe = CreateRectRgn(0, 0, 0, 0);
            assert!(apply_legacy_frame(hwnd, false));
            assert_ne!(GetWindowRgn(hwnd, probe), 0);
            assert_eq!(PtInRegion(probe, 0, 0), 0);
            assert_ne!(PtInRegion(probe, 799, 300), 0);
            assert!(apply_legacy_frame(hwnd, false)); // equal region is a no-op
            assert_ne!(
                SetWindowPos(
                    hwnd,
                    null_mut(),
                    0,
                    0,
                    420,
                    720,
                    SWP_NOACTIVATE | SWP_NOZORDER
                ),
                0
            );
            assert!(apply_legacy_frame(hwnd, false));
            assert_ne!(GetWindowRgn(hwnd, probe), 0);
            assert_ne!(PtInRegion(probe, 419, 360), 0);
            assert_eq!(PtInRegion(probe, 799, 300), 0);
            assert!(apply_legacy_frame(hwnd, true));
            assert_eq!(GetWindowRgn(hwnd, probe), 0);
            assert!(apply_legacy_frame(hwnd, false));
            assert_ne!(GetWindowRgn(hwnd, probe), 0);
            DeleteObject(probe);
            DestroyWindow(hwnd);
        }
    }
}
