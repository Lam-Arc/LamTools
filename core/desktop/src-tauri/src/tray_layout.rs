//! Win32 tray geometry. Only monitor work areas/anchors are physical pixels.
pub const PRIMARY_W: f64 = 224.0;
pub const PRIMARY_H: f64 = 202.0;
const CHILD_W: f64 = 178.0;
const PAD: f64 = 10.0;
const EDGE: f64 = 3.0;
const GAP: f64 = 2.0;

#[derive(Clone, Copy, Debug)]
pub(crate) struct WorkArea {
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
}

pub(crate) struct Layout {
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
    pub primary_x: f64,
    pub primary_y: f64,
    pub primary_width: f64,
    pub secondary_x: f64,
    pub secondary_y: f64,
    pub secondary_width: f64,
    pub max_height: f64,
    pub side: &'static str,
}

/// Calibrate the OS per-monitor scale with the actual WebView CSS scale.
pub(crate) fn css_scale(browser: f64, current: f64, target: f64) -> f64 {
    if browser.is_finite() && (0.5..=8.0).contains(&browser) {
        (browser * target / current).clamp(0.5, 8.0)
    } else {
        target
    }
}

pub(crate) fn layout(
    anchor: (i32, i32),
    work: WorkArea,
    scale: f64,
    sub: Option<(f64, f64)>,
) -> Layout {
    // Pad the native transparent window as well as the visible cards, so shadows
    // stay inside the work area and do not cover a vertical or upper taskbar.
    let w = f64::from(work.width.max(1)) / scale;
    let h = f64::from(work.height.max(1)) / scale;
    let px = (f64::from(anchor.0) - f64::from(work.x)) / scale;
    let py = (f64::from(anchor.1) - f64::from(work.y)) / scale;
    let pad = PAD.min((w.min(h) / 8.0).floor());
    let margin = pad + EDGE.min(pad);
    let pw = PRIMARY_W.min(w - 2.0 * margin).max(1.0);
    let ph = PRIMARY_H.min(h - 2.0 * margin).max(1.0);
    let sw = CHILD_W.min(w - 2.0 * margin).max(1.0);
    let main_x = (px - pw + 8.0)
        .max(margin)
        .min((w - pw - margin).max(margin));
    let above = py - ph - 6.0;
    let below = py + 6.0;
    let main_y = (if above >= margin { above } else { below })
        .max(margin)
        .min((h - ph - margin).max(margin));
    let (mut cx, mut cy, mut cw, mut ch, mut side) = (main_x, main_y, 0.0, 0.0, "right");
    if let Some((row, height)) = sub {
        cw = sw;
        ch = height.max(36.0).min(h - 2.0 * margin).max(1.0);
        let right = main_x + pw + GAP;
        let left = main_x - sw - GAP;
        if right + sw <= w - margin {
            cx = right;
        } else if left >= margin {
            cx = left;
            side = "left";
        } else {
            cw = pw;
            side = "inside";
            ch = ph;
        }
        if side != "inside" {
            cy = (main_y + row - 2.0)
                .max(margin)
                .min((h - ch - margin).max(margin));
        }
    }
    let x = main_x.min(cx) - pad;
    let y = main_y.min(cy) - pad;
    let width = (main_x + pw).max(cx + cw) - x + pad;
    let height = (main_y + ph).max(cy + ch) - y + pad;
    Layout {
        x: work.x + (x * scale).round() as i32,
        y: work.y + (y * scale).round() as i32,
        width: (width * scale).round() as i32,
        height: (height * scale).round() as i32,
        primary_x: main_x - x,
        primary_y: main_y - y,
        primary_width: pw,
        secondary_x: cx - x,
        secondary_y: cy - y,
        secondary_width: cw,
        max_height: if side == "inside" {
            ph
        } else {
            h - 2.0 * margin
        },
        side,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn taskbars_scales_and_secondary_screen_keep_both_windows_visible() {
        for scale in [1.0, 1.25, 1.5, 1.75, 2.0] {
            for (x, y, w, h) in [
                (0, 0, 2560, 1400),
                (-1920, -40, 1920, 1040),
                (20, 40, 1400, 748),
                (0, 0, 1220, 720),
                (-720, 0, 720, 1240),
                (600, 768, 640, 444),
            ] {
                let a = WorkArea {
                    x,
                    y,
                    width: w,
                    height: h,
                };
                for anchor in [
                    (x - 10, y + h - 10),
                    (x + 8, y - 30),
                    (x + w + 10, y + h - 7),
                    (x + w / 2, y + h + 10),
                ] {
                    let alone = layout(anchor, a, scale, None);
                    let both = layout(anchor, a, scale, Some((99.0, 193.0)));
                    for r in [&alone, &both] {
                        assert!(r.x >= x && r.y >= y);
                        assert!(r.x + r.width <= x + w && r.y + r.height <= y + h);
                    }
                    assert!(
                        ((alone.x as f64 + alone.primary_x * scale)
                            - (both.x as f64 + both.primary_x * scale))
                            .abs()
                            <= 1.0
                    );
                    assert!(
                        ((alone.y as f64 + alone.primary_y * scale)
                            - (both.y as f64 + both.primary_y * scale))
                            .abs()
                            <= 1.0
                    );
                }
            }
        }
    }
    #[test]
    fn browser_css_pixels_are_preserved_even_if_platform_dpi_disagrees() {
        let w = WorkArea {
            x: 0,
            y: 0,
            width: 2560,
            height: 1400,
        };
        let s = css_scale(1.48, 1.0, 1.0);
        let r = layout((2550, 1420), w, s, None);
        assert_eq!(r.width, 361);
        assert_eq!(r.height, 329);
        assert!((css_scale(1.48, 1.5, 2.0) - 1.973333).abs() < 0.0001);
        assert_eq!(css_scale(f64::NAN, 1.5, 2.0), 2.0);
    }
    #[test]
    fn direction_depends_on_available_space_and_drills_in_when_narrow() {
        let wide = WorkArea {
            x: 0,
            y: 0,
            width: 1920,
            height: 1040,
        };
        assert_eq!(
            layout((30, 1040), wide, 1.0, Some((52.0, 90.0))).side,
            "right"
        );
        assert_eq!(
            layout((1910, 1040), wide, 1.5, Some((52.0, 90.0))).side,
            "left"
        );
        let narrow = WorkArea {
            x: -720,
            y: 0,
            width: 720,
            height: 1200,
        };
        assert_eq!(
            layout((-10, 1200), narrow, 2.0, Some((52.0, 90.0))).side,
            "inside"
        );
    }
}
