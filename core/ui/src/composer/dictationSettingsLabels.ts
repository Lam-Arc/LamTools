import { uiLanguage } from '@/i18n/index.ts'

const labels = {
  heading: ['语音识别', '語音辨識', '音声認識', 'Speech recognition'],
  about: ['把语音转成草稿，不自动发送。', '將語音轉成草稿，不會自動傳送。', '音声を下書きに変換します。自動送信はしません。', 'Turn speech into a draft. Nothing is sent automatically.'],
  offline: ['本机处理', '本機處理', '端末内で処理', 'On-device'],
  shortcut: ['听写快捷键', '聽寫快捷鍵', '音声入力のショートカット', 'Dictation shortcut'],
  shortcutAbout: ['在 Sunday 聊天窗口按一次开始，再按一次结束。', '在 Sunday 聊天視窗按一次開始，再按一次結束。', 'Sunday のチャット画面で、1 回押すと開始し、もう 1 回押すと終了します。', 'Press once to start, and again to finish, in the Sunday chat window.'],
  record: ['更改', '變更', '変更', 'Change'],
  recordOn: ['正在录制', '正在錄製', '入力待ち', 'Recording shortcut'],
  disabled: ['未启用', '未啟用', 'オフ', 'Off'],
  disable: ['关闭快捷键', '關閉快捷鍵', 'ショートカットをオフ', 'Turn off shortcut'],
  enable: ['启用快捷键', '啟用快捷鍵', 'ショートカットをオン', 'Turn on shortcut'],
  reset: ['恢复默认', '恢復預設', '既定に戻す', 'Reset to default'],
  space: ['空格', '空白鍵', 'Space', 'Space'],
  instructions: ['按住 Ctrl + Shift 或 Ctrl + Alt，再按字母或空格。Esc 取消。', '按住 Ctrl + Shift 或 Ctrl + Alt，再按字母或空白鍵。Esc 取消。', 'Ctrl + Shift または Ctrl + Alt と、文字または Space を押します。Esc でキャンセルします。', 'Hold Ctrl + Shift or Ctrl + Alt, then press a letter or Space. Esc cancels.'],
  modifiers: ['请先按住 Ctrl + Shift 或 Ctrl + Alt。', '請先按住 Ctrl + Shift 或 Ctrl + Alt。', 'Ctrl + Shift または Ctrl + Alt を押してください。', 'Hold Ctrl + Shift or Ctrl + Alt first.'],
  key: ['请选择字母或空格。', '請選擇字母或空白鍵。', '文字または Space を選んでください。', 'Choose a letter or Space.'],
  occupied: ['这个组合已经有其他用途，换一组键试试。', '這個組合已有其他用途，請換一組按鍵。', 'この組み合わせは既に使われています。別のキーを選んでください。', 'That combination is already in use. Try another.'],
  saved: ['已保存', '已儲存', '保存しました', 'Saved'],
  saveIssue: ['无法保存设置，请稍后再试。', '無法儲存設定，請稍後再試。', '設定を保存できませんでした。もう一度お試しください。', 'Could not save the setting. Try again.'],
  models: ['离线语音包', '離線語音套件', 'オフライン音声パック', 'Offline speech packs'],
  modelAbout: ['下载一次即可离线使用，不保存录音。', '下載一次即可離線使用，不會儲存錄音。', '一度ダウンロードすればオフラインで使えます。録音は保存しません。', 'Download once to use offline. Recordings are not saved.'],
  current: ['默认使用', '預設使用', '既定', 'Selected'],
  use: ['设为默认', '設為預設', '既定にする', 'Use by default'],
  ready: ['已就绪', '已就緒', '利用可能', 'Ready'],
  continuous: ['连续语音', '連續語音', '連続音声入力', 'Continuous speech'],
  continuousAbout: ['自动识别一轮什么时候说完。通过输入框麦克风的右键菜单开启。', '自動辨識何時說完一輪。從輸入框麥克風的右鍵選單啟用。', '発話の終わりを自動で検出します。入力欄のマイクを右クリックして有効にします。', 'Detects when you finish speaking. Turn it on from the composer microphone’s right-click menu.'],
  statusIssue: ['暂时读不到语音包状态。', '暫時無法讀取語音套件狀態。', '音声パックの状態を取得できません。', 'Could not load speech pack status.'],
  downloading: ['下载', '下載', 'ダウンロード', 'Download'],
  cancelRecording: ['已取消录制', '已取消錄製', '入力をキャンセルしました', 'Shortcut recording canceled'],
} as const

type SpeechLabel = keyof typeof labels
const languageIndex = { 'zh-CN': 0, 'zh-TW': 1, ja: 2, en: 3 } as const
export function speechLabel(key: SpeechLabel) {
  return labels[key][languageIndex[uiLanguage.value]]
}
