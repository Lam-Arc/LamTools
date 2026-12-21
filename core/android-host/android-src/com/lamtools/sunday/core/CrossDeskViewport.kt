package com.lamtools.sunday.core

import kotlin.math.round

// user:“检修”+(画面区域贴齐 WebView 边缘时，从取整后的两条边求尺寸，避免多算一像素而结束会话)。
internal fun crossDeskSurfacePixels(left: Double, top: Double, width: Double, height: Double, scale: Double): IntArray {
  val x = round(left * scale).toInt()
  val y = round(top * scale).toInt()
  val right = round((left + width) * scale).toInt()
  val bottom = round((top + height) * scale).toInt()
  return intArrayOf(x, y, right - x, bottom - y)
}


// An out-of-window measurement is not a new permission decision. Never accept
// overflow or reduce a genuine crop to a different image.
internal fun crossDeskRectFits(x: Int, y: Int, width: Int, height: Int, webWidth: Int, webHeight: Int): Boolean =
  x >= 0 && y >= 0 && width > 0 && height > 0 && x < webWidth && y < webHeight &&
    width <= webWidth - x && height <= webHeight - y

// LEFT gravity places the view at rootInWindowX + paddingLeft + leftMargin.
// The first pixel then lies at the outer app window's exclusive right edge.
internal fun crossDeskOffWindowLeft(windowWidth: Int, rootInWindowX: Int, paddingLeft: Int): Int =
  (windowWidth.toLong() - rootInWindowX - paddingLeft).coerceIn(0L, Int.MAX_VALUE.toLong()).toInt()

internal fun crossDeskMatchesLayout(box: IntArray, l: Int, t: Int, r: Int, b: Int): Boolean =
  box[0] == l && box[1] == t && box[2] == r && box[3] == b
