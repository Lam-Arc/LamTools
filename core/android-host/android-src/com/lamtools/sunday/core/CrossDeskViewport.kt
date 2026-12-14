package com.lamtools.sunday.core

import kotlin.math.round

// 说明：(从原图可见比例求裁切边缘，最大四倍，允许边缘的浮点误差)。
internal fun cropPixels(w: Int, h: Int, rect: DoubleArray): IntArray? {
  if (rect.size != 4 || w <= 0 || h <= 0 || rect.any { !it.isFinite() }) return null
  val (x,y,width,height) = rect
  if (x < 0 || y < 0 || width < .249 || height < .249 || x + width > 1.000001 || y + height > 1.000001) return null
  val box = crossDeskSurfacePixels(x*w,y*h,width*w,height*h,1.0)
  return if (box[2] > 0 && box[3] > 0) intArrayOf(box[0],box[1],box[0]+box[2],box[1]+box[3]) else null
}

// 说明：(本次原生调用内完成左键按下、移动和释放，不把按住状态留给下一次网络请求)。
internal fun crossDeskDrag(x:Float,y:Float,toX:Float,toY:Float, send:(Float,Float,Int)->Boolean):Boolean {
  if (listOf(x,y,toX,toY).any { it !in 0f..1f } || !send(x,y,0) || !send(x,y,1)) return false
  var px=x
  var py=y
  var released:Boolean
  try {
    for (i in 1..8) {
      px=x+(toX-x)*i/8
      py=y+(toY-y)*i/8
      if (!send(px,py,0)) return false
    }
  } finally { released=send(px,py,2) }
  return released
}

// 说明：(重连只短暂显示缩小的本地画面，窗口失效或已有新画面时丢弃)。
internal fun recoverySize(width: Int, height: Int): IntArray? {
  if (width <= 0 || height <= 0) return null
  val scale = minOf(1.0, 960.0 / maxOf(width, height))
  return intArrayOf(maxOf(1, round(width * scale).toInt()), maxOf(1, round(height * scale).toInt()))
}
internal fun allowRecoveryFrame(sameRequest: Boolean, foreground: Boolean, attached: Boolean, replaced: Boolean) =
  sameRequest && foreground && attached && !replaced

// 说明：(画面区域贴齐 WebView 边缘时，从取整后的两条边求尺寸，避免多算一像素而结束会话)。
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
