/**
 * Height cap for the main composer editor.
 *
 * The editor grows with its content until the cap, then scrolls inside the
 * capped box instead of stretching the composer card any further.
 */

// 说明：(主输入栏
// 编辑器最多长到 8 行文字的高度，再多就在框内滚动)。
// 说明：(上限仍是 8 行；问题是个别 WebView 里
// CodeMirror 注入的主题样式没生效，限高必须同时写进滚动容器和静态样式)。
export const COMPOSER_EDITOR_MAX_LINES = 8

/** Matches the `.cm-content` vertical padding set in the same editor theme. */
export const COMPOSER_EDITOR_CONTENT_PADDING = '8px'

/**
 * Height that fits exactly `COMPOSER_EDITOR_MAX_LINES` content lines:
 * lines × line-height plus the top and bottom content padding.
 */
export function composerEditorMaxHeight(
  lineHeight = '1.6em',
  contentPadding = COMPOSER_EDITOR_CONTENT_PADDING,
): string {
  return `calc(${COMPOSER_EDITOR_MAX_LINES} * ${lineHeight} + 2 * ${contentPadding})`
}
