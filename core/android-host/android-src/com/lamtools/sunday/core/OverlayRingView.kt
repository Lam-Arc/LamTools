package com.lamtools.sunday.core

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Typeface
import android.view.MotionEvent
import android.view.View
import org.json.JSONObject
import java.io.File
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.sin

/**
 * 一个扇区：桌面 Ping 环配置里的一项，手机只读不改。
 *
 * 字段与 `core/ui/src/pet/config.ts` 的 `PingSectorConfig` 逐项对应，因为配置就是同一份
 * JSON 文件，手机上不能再发明第二套含义。
 */
data class OverlaySector(
  val id: String,
  val label: String,
  val icon: String,
  val kind: String,
  val color: String,
  val prompt: String?,
)

data class OverlayRingConfig(
  val radiusDp: Float,
  val ringWidthDp: Float,
  val sectors: List<OverlaySector>,
)

// 说明：
// (所以默认值写在这里：没有桌面配置的手机也必须能开环)。
private val DEFAULT_SECTORS = listOf(
  OverlaySector("question", "提问", "?", "question", "#6AA8FF", "？"),
  OverlaySector("exclamation", "注意", "!", "exclamation", "#FF9F5A", "！"),
  OverlaySector("note", "记录", "记", "note", "#7ED6A5", "记录"),
  OverlaySector("chat", "对话", "聊", "chat", "#8FD6FF", null),
  OverlaySector("switch", "切换会话", "⇄", "switch", "#BFC7D5", null),
)

private val DEFAULT_CONFIG = OverlayRingConfig(112f, 14f, DEFAULT_SECTORS)

/**
 * 读桌宠配置里的 `ping` 段。
 *
 * 说明：
 * (手机端只读根环：没有 group 的启用项；子环项在这一版不画，选了会明说暂不支持)。
 */
fun readOverlayRingConfig(context: Context): OverlayRingConfig {
  val file = File(File(File(File(context.filesDir, "runtime"), "userdata"), ".lam"), "pet/config.json")
  val text = try {
    if (file.isFile) file.readText() else return DEFAULT_CONFIG
  } catch (error: Throwable) {
    return DEFAULT_CONFIG
  }
  val ping = try {
    JSONObject(text).optJSONObject("ping")
  } catch (error: Throwable) {
    null
  } ?: return DEFAULT_CONFIG

  // 配置里的 radius/ringWidth 是按桌面窗口像素写的；手机按 dp 解释并夹到能放进屏幕的范围，
  // 否则一个 132 的默认半径在 392dp 宽的屏幕上整圈会被切掉。
  val radius = ping.optDouble("radius", DEFAULT_CONFIG.radiusDp.toDouble()).toFloat().coerceIn(70f, 118f)
  val ringWidth = ping.optDouble("ringWidth", DEFAULT_CONFIG.ringWidthDp.toDouble()).toFloat().coerceIn(8f, 26f)

  val array = ping.optJSONArray("sectors") ?: return OverlayRingConfig(radius, ringWidth, DEFAULT_SECTORS)
  val sectors = ArrayList<OverlaySector>()
  for (index in 0 until array.length()) {
    val item = array.optJSONObject(index) ?: continue
    if (!item.optBoolean("enabled", true)) continue
    // v1 只画根环：属于某个子轮盘的项在这里不可达。
    if (item.optString("group").isNotEmpty()) continue
    sectors.add(
      OverlaySector(
        id = item.optString("id"),
        label = item.optString("label"),
        icon = item.optString("icon"),
        kind = item.optString("kind"),
        color = item.optString("color", "#6AA8FF"),
        prompt = item.optString("prompt").ifEmpty { null },
      ),
    )
  }
  if (sectors.isEmpty()) return OverlayRingConfig(radius, ringWidth, DEFAULT_SECTORS)
  return OverlayRingConfig(radius, ringWidth, sectors)
}

/** Compact edge dial: only the current capsule is present at rest.
 * The other items orbit a true circle outside the display and fade in/out.
 * Tap to open, rotate with a vertical/arc gesture, release to select.
 */
class OverlayRingView(
  context: Context,
  private var config: OverlayRingConfig,
  private var expanded: Boolean,
  private var rightEdge: Boolean,
  initialIndex: Int = 0,
  private val onSector: (OverlaySector) -> Unit,
  private val onDismiss: () -> Unit,
  private val onTapOutside: () -> Unit,
) : View(context) {
  private val density = resources.displayMetrics.density
  private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
  private val colors = android.animation.ArgbEvaluator()
  private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply {
    textAlign = Paint.Align.CENTER
    typeface = Typeface.create(Typeface.DEFAULT, Typeface.NORMAL)
  }
  private val shape = Path()
  private val iconPath = Path()
  // Cache the unit superellipse; each animation frame only scales/translates it.
  private val unitEnds = FloatArray(66).also { points ->
    for (i in 0..32) {
      val angle = -Math.PI/2 + Math.PI*i/32
      fun curve(v: Double) = kotlin.math.sign(v)*Math.pow(kotlin.math.abs(v), 2.0/2.35).toFloat()
      points[i*2] = curve(kotlin.math.cos(angle)).toFloat()
      points[i*2+1] = curve(kotlin.math.sin(angle)).toFloat()
    }
  }
  private data class LabelMetrics(val label: String, val width: Float)
  private var labelScale = -1f
  private var labelMetrics = emptyList<LabelMetrics>()
  private var describedIndex = -1
  private val expire = Runnable { onDismiss() }
  private var reveal = if (expanded) 0f else 1f
  private var turn = initialIndex.coerceIn(0, (config.sectors.size-1).coerceAtLeast(0)).toFloat()
  private var animator: android.animation.ValueAnimator? = null
  private var downY = 0f
  private var downX = 0f
  private var startTurn = turn
  private var drag = false
  private var pressed = false
  private var completing = false
  private val radius get() = 54f*density
  private val step = .70f
  private val focusX: Float get() = if (rightEdge) width - 43f*density else 43f*density
  private val focusY: Float get() = height*.5f
  private val dark: Boolean get() = resources.configuration.uiMode and
    android.content.res.Configuration.UI_MODE_NIGHT_MASK == android.content.res.Configuration.UI_MODE_NIGHT_YES
  private val baseSurface get() = if (dark) 0xE4222630.toInt() else 0xE1C9CFD7.toInt()
  private val activeSurface get() = if (dark) 0xF13A414C.toInt() else 0xF1C6CFD9.toInt()
  private val baseForeground get() = if (dark) 0xFFDFE3EA.toInt() else 0xFF303742.toInt()
  private val activeForeground get() = if (dark) 0xFFF6F7F9.toInt() else 0xFF1F2933.toInt()
  private val hairline get() = if (dark) 0x42FFFFFF else 0x300F1926

  private data class Node(
    val index: Int, val x: Float, val y: Float, val w: Float, val h: Float,
    val alpha: Float, val focus: Float, val label: String
  )

  init {
    isClickable = true
    isFocusable = true
    importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_YES
    updateDescription()
    // This small translucent overlay uses a single retained software surface.
    // Hardware path blur was slower in repeatable Android emulator measurements.
    setLayerType(LAYER_TYPE_SOFTWARE, null)
  }

  private fun wrapIndex(index: Int): Int {
    val count = config.sectors.size.coerceAtLeast(1)
    return ((index % count) + count) % count
  }

  private fun focusedIndex() = wrapIndex(kotlin.math.round(turn).toInt())
  private fun updateDescription() {
    val index = focusedIndex()
    if (index == describedIndex) return
    describedIndex = index
    val label = config.sectors.getOrNull(index)?.label ?: ""
    contentDescription = if (expanded) "Pin 拨盘，$label" else "Pin 拨盘，$label，点击打开"
  }

  private fun smooth(x: Float): Float {
    val t = x.coerceIn(0f, 1f)
    return t*t*t*(t*(t*6f-15f)+10f)
  }

  private fun animateValue(from: Float, to: Float, duration: Long, update: (Float) -> Unit, end: (() -> Unit)? = null) {
    animator?.cancel()
    var cancelled = false
    animator = android.animation.ValueAnimator.ofFloat(from, to).apply {
      this.duration = duration
      interpolator = android.animation.TimeInterpolator { smooth(it) }
      addUpdateListener { update(it.animatedValue as Float); invalidate() }
      addListener(object : android.animation.AnimatorListenerAdapter() {
        override fun onAnimationCancel(animation: android.animation.Animator) { cancelled = true }
        override fun onAnimationEnd(animation: android.animation.Animator) {
          if (!cancelled) end?.invoke()
        }
      })
      start()
    }
  }

  fun setDialState(nextConfig: OverlayRingConfig, open: Boolean, right: Boolean, selected: Int) {
    animator?.cancel()
    removeCallbacks(expire)
    if (config != nextConfig) {
      config = nextConfig
      labelScale = -1f
    }
    expanded = open
    rightEdge = right
    turn = selected.coerceIn(0, (config.sectors.size-1).coerceAtLeast(0)).toFloat()
    pressed = false
    drag = false
    completing = false
    reveal = if (open) 0f else 1f
    describedIndex = -1
    updateDescription()
    if (open) {
      animateValue(0f, 1f, 180L, { reveal = it })
      postDelayed(expire, 15000L)
    }
    invalidate()
  }

  fun setEdge(right: Boolean) {
    if (rightEdge == right) return
    rightEdge = right
    invalidate()
  }

  override fun onAttachedToWindow() {
    super.onAttachedToWindow()
    if (expanded) {
      animateValue(0f, 1f, 180L, { reveal = it })
      postDelayed(expire, 15000L)
    }
  }

  override fun onDetachedFromWindow() {
    animator?.cancel()
    removeCallbacks(expire)
    super.onDetachedFromWindow()
  }

  private fun nodeLayout(): List<Node> {
    val count = config.sectors.size
    if (count == 0) return emptyList()
    val scale = resources.displayMetrics.scaledDensity
    if (labelScale != scale) {
      labelScale = scale
      text.textSize = 12f*scale
      val textPaint = android.text.TextPaint(text)
      labelMetrics = config.sectors.map { sector ->
        val label = android.text.TextUtils.ellipsize(sector.label, textPaint, 57f*density, android.text.TextUtils.TruncateAt.END).toString()
        LabelMetrics(label, text.measureText(label))
      }
    }
    val direction = if (rightEdge) 1f else -1f
    return config.sectors.mapIndexedNotNull { index, _ ->
      // Shortest signed angular offset supports arbitrary custom sector counts.
      val d = ((index - turn + count/2f) % count + count) % count - count/2f
      val distance = kotlin.math.abs(d)
      val focus = 1f-smooth(distance/.72f)
      if (!expanded && index != focusedIndex()) return@mapIndexedNotNull null
      val amount = if (expanded) reveal else 0f
      val edgeVisibility = 1f-smooth((distance-1.10f)/1.22f)
      val alphaBase = (focus + (1f-focus)*amount*edgeVisibility*.62f).coerceIn(0f,1f)
      if (alphaBase < .025f) return@mapIndexedNotNull null
      val angle = d*step*amount
      val orbitX = focusX + direction*radius*(1f-cos(angle))
      val y = focusY + radius*sin(angle)
      val miniScale = .63f + .37f*edgeVisibility
      val miniW = 30f*density*miniScale
      val miniH = 22f*density*miniScale
      val metrics = labelMetrics[index]
      val label = metrics.label
      val fullW = (metrics.width + 39f*density).coerceIn(66f*density,96f*density)
      val w = miniW + (fullW-miniW)*focus
      val h = miniH + (34f*density-miniH)*focus
      val x = if (focus>.001f) {
        val minX=w*.5f+2f*density
        orbitX.coerceIn(minX,(width-minX).coerceAtLeast(minX))
      } else orbitX
      val clearance = if (rightEdge) width-x-w*.5f else x-w*.5f
      val alpha = alphaBase*(focus+(1f-focus)*smooth((clearance+3f*density)/(11f*density)))
      if (alpha < .025f) return@mapIndexedNotNull null
      Node(index,x,y,w,h,alpha,focus,label)
    }.sortedBy { it.focus }
  }

  // Smooth superellipse ends: curvature approaches zero at their straight joins.
  private fun capsule(cx: Float, cy: Float, w: Float, h: Float) {
    val r = h*.5f
    val straight = (w*.5f-r).coerceAtLeast(0f)
    shape.reset()
    for (half in 0..1) {
      val sign = if (half == 0) 1f else -1f
      for (i in 0..32) {
        val x = cx + sign*straight + sign*r*unitEnds[i*2]
        val y = cy + sign*r*unitEnds[i*2+1]
        if (half == 0 && i == 0) shape.moveTo(x,y) else shape.lineTo(x,y)
      }
    }
    shape.close()
  }

  private fun faded(color: Int, alpha: Float): Int {
    val a = ((color ushr 24)*alpha).toInt().coerceIn(0,255)
    return color and 0x00ffffff or (a shl 24)
  }

  override fun onDraw(canvas: Canvas) {
    super.onDraw(canvas)
    for (node in nodeLayout()) {
      if (node.alpha < .016f) continue
      val sector = config.sectors[node.index]
      capsule(node.x,node.y,node.w,node.h)
      val background = colors.evaluate(node.focus,baseSurface,activeSurface) as Int
      val foreground = colors.evaluate(node.focus,baseForeground,activeForeground) as Int
      paint.style = Paint.Style.FILL
      paint.color = faded(0x0A0A1220,node.alpha)
      paint.setShadowLayer(5f*density,0f,2.5f*density,faded(0x36091220,node.alpha))
      canvas.drawPath(shape,paint)
      paint.color = faded(background,node.alpha)
      paint.setShadowLayer(1.5f*density,0f,.7f*density,faded(0x30091220,node.alpha))
      canvas.drawPath(shape,paint)
      paint.clearShadowLayer()
      paint.style = Paint.Style.STROKE
      paint.strokeWidth = .7f*density
      paint.color = faded(hairline,node.alpha)
      canvas.drawPath(shape,paint)
      val textReveal = smooth((node.focus-.55f)/.45f)
      val iconSize = (15f+3f*node.focus)*density
      val iconX = node.x - (node.w*.5f-17f*density).coerceAtLeast(0f)*textReveal
      drawSectorIcon(canvas,sector.kind,sector.icon,iconX,node.y,iconSize,faded(foreground,node.alpha))
      if (textReveal > .001f) {
        text.color = faded(foreground,node.alpha*textReveal)
        text.textSize = 12f*resources.displayMetrics.scaledDensity
        val x = node.x - node.w*.5f + 35f*density + text.measureText(node.label)*.5f
        canvas.drawText(node.label,x,node.y-(text.ascent()+text.descent())*.5f,text)
      }
    }
  }

  private fun nodeAt(x: Float, y: Float): Int? {
    val nodes = nodeLayout().filter { it.alpha >= .25f }
    return nodes.filter {
      kotlin.math.abs(x-it.x) <= maxOf(it.w/2,22f*density) &&
      kotlin.math.abs(y-it.y) <= maxOf(it.h/2,22f*density)
    }.minByOrNull { hypot(x-it.x,y-it.y) }?.index
  }

  private fun choose(index: Int) {
    if (completing || index !in config.sectors.indices) return
    completing = true
    removeCallbacks(expire)
    val count = config.sectors.size
    val delta = ((index-turn+count/2f)%count+count)%count-count/2f
    animateValue(turn,turn+delta,110L,{turn=it}, {
      updateDescription()
      onSector(config.sectors[index])
    })
  }

  override fun onTouchEvent(event: MotionEvent): Boolean {
    if (!expanded) return super.onTouchEvent(event)
    if (completing) return true
    when(event.actionMasked) {
      MotionEvent.ACTION_OUTSIDE -> { onTapOutside(); return true }
      MotionEvent.ACTION_DOWN -> {
        removeCallbacks(expire); pressed=true; drag=false
        // Finish unfolding before taking over the dial so its geometry stays stable.
        animator?.cancel(); reveal=1f; startTurn=turn
        downX=event.rawX; downY=event.rawY; invalidate(); return true
      }
      MotionEvent.ACTION_MOVE -> {
        if (!pressed) return true
        val dx=event.rawX-downX
        val dy=event.rawY-downY
        if (!drag && hypot(dx,dy)>6f*density) drag=true
        if (drag) {
          turn=startTurn-dy/(radius*step)
          updateDescription()
          postInvalidateOnAnimation()
        }
        return true
      }
      MotionEvent.ACTION_UP -> {
        if (!pressed) return true
        pressed=false
        performClick()
        val index=if (drag) focusedIndex() else nodeAt(event.x,event.y)
        if (index == null) onDismiss() else choose(index)
        return true
      }
      MotionEvent.ACTION_CANCEL -> { pressed=false; onDismiss(); return true }
    }
    return true
  }

  override fun performClick(): Boolean { super.performClick(); return true }
  override fun onInitializeAccessibilityNodeInfo(info: android.view.accessibility.AccessibilityNodeInfo) {
    super.onInitializeAccessibilityNodeInfo(info)
    config.sectors.forEachIndexed { index, sector ->
      info.addAction(android.view.accessibility.AccessibilityNodeInfo.AccessibilityAction(0x100000 + index,sector.label))
    }
    if (expanded) info.addAction(android.view.accessibility.AccessibilityNodeInfo.AccessibilityAction(0x110000,"关闭"))
  }
  override fun performAccessibilityAction(action: Int, arguments: android.os.Bundle?): Boolean {
    if (action==0x110000 && expanded) { onDismiss(); return true }
    val index=action-0x100000
    if (index in config.sectors.indices) {
      if (expanded) choose(index) else onSector(config.sectors[index])
      return true
    }
    return super.performAccessibilityAction(action,arguments)
  }

  // Consistent 24-unit line geometry; never use oversized CJK characters as icons.
  private fun drawSectorIcon(canvas: Canvas, kind: String, icon: String, x: Float, y: Float, size: Float, color: Int) {
    canvas.save()
    canvas.translate(x-size/2,y-size/2)
    canvas.scale(size/24f,size/24f)
    paint.style = Paint.Style.STROKE
    paint.strokeWidth = 1.85f
    paint.strokeCap = Paint.Cap.ROUND
    paint.strokeJoin = Paint.Join.ROUND
    paint.color = color
    iconPath.reset()
    fun line(vararg coords: Float) {
      iconPath.moveTo(coords[0],coords[1])
      for (i in 2 until coords.size step 2) iconPath.lineTo(coords[i],coords[i+1])
    }
    val resolved = when(kind) {
      "question","exclamation","note","select","chat","switch" -> kind
      else -> when(icon) {
        "?", "question", "message-circle-question-mark" -> "question"
        "!", "alert", "triangle-alert" -> "exclamation"
        "记", "note", "notebook-pen" -> "note"
        "聊", "chat", "messages-square" -> "chat"
        "⇄", "switch", "arrow-left-right" -> "switch"
        else -> "custom"
      }
    }
    when(resolved) {
      "question" -> {
        iconPath.moveTo(8.5f,9f)
        iconPath.cubicTo(8.8f,5.2f,15.5f,5.2f,15.5f,9f)
        iconPath.cubicTo(15.5f,12f,12f,12.1f,12f,14.4f)
        canvas.drawCircle(12f,17.3f,.5f,paint)
        iconPath.moveTo(21f,11.5f); iconPath.cubicTo(21f,17f,16.9f,21f,11.5f,21f)
        iconPath.cubicTo(10f,21f,8.5f,20.6f,7.3f,20f)
        iconPath.lineTo(3f,21f); iconPath.lineTo(4.1f,16.7f)
        iconPath.cubicTo(3.4f,15.3f,3f,13.8f,3f,11.5f)
        iconPath.cubicTo(3f,6.5f,7f,2.5f,12f,2.5f)
        iconPath.cubicTo(17f,2.5f,21f,6.5f,21f,11.5f)
      }
      "exclamation" -> {
        line(10.5f,3.7f,3f,17.8f,4.6f,20.3f,19.4f,20.3f,21f,17.8f,13.5f,3.7f,10.5f,3.7f)
        line(12f,8.3f,12f,13.1f); canvas.drawCircle(12f,16.6f,.45f,paint)
      }
      "note" -> {
        canvas.drawRoundRect(4f,3f,17.4f,21f,2f,2f,paint)
        line(2.4f,7f,5.2f,7f); line(2.4f,12f,5.2f,12f); line(2.4f,17f,5.2f,17f)
        line(8.5f,8f,13f,8f)
        line(11.2f,16.4f,12f,13.3f,19.5f,5.8f,22.1f,8.4f,14.6f,15.9f,11.2f,16.4f)
      }
      "chat" -> {
        iconPath.moveTo(7f,17f); iconPath.lineTo(3f,20f); iconPath.lineTo(3f,5.8f)
        iconPath.quadTo(3f,4f,4.8f,4f); iconPath.lineTo(15.2f,4f)
        iconPath.quadTo(17f,4f,17f,5.8f); iconPath.lineTo(17f,14.2f)
        iconPath.quadTo(17f,16f,15.2f,16f); iconPath.lineTo(7f,16f); iconPath.close()
        iconPath.moveTo(20f,8f); iconPath.quadTo(22f,8f,22f,10f)
        iconPath.lineTo(22f,20.7f); iconPath.lineTo(18.5f,18f); iconPath.lineTo(11f,18f)
        line(7f,9f,13f,9f); line(7f,12f,10.5f,12f)
      }
      "switch" -> {
        line(3f,8f,20.5f,8f,16f,3.5f); line(20.5f,8f,16f,12.5f)
        line(21f,16f,3.5f,16f,8f,11.5f); line(3.5f,16f,8f,20.5f)
      }
      "select" -> {
        line(3f,8f,3f,3f,8f,3f); line(16f,3f,21f,3f,21f,8f)
        line(21f,16f,21f,21f,16f,21f); line(8f,21f,3f,21f,3f,16f)
      }
      else -> {
        line(12f,2.5f,14.4f,9.5f,21.5f,12f,14.4f,14.5f,12f,21.5f,9.6f,14.5f,2.5f,12f,9.6f,9.5f,12f,2.5f)
      }
    }
    canvas.drawPath(iconPath, paint)
    canvas.restore()
  }

}
