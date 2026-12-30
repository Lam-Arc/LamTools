// user:“重做这个界面 UI，完全重做”+(下载页共用一个滚动面，布局消息不扩展插件操作权限)。
export function downloadDocumentHeight(page: { plugin: string; id: string }, height: unknown): number | null {
  if (page.plugin !== 'easynet' || page.id !== 'transfer') return null
  return typeof height === 'number' && Number.isSafeInteger(height) && height >= 160 && height <= 40000 ? height : null
}
