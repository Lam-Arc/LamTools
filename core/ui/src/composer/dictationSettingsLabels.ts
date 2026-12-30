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
  models: ['语音识别模块', '語音辨識模組', '音声認識モジュール', 'Speech recognition module'],
  modelAbout: ['支持中文、英文和中英混说。下载后可离线使用。', '支援中文、英文和中英混說。下載後可離線使用。', '中国語・英語・両言語の混在に対応。ダウンロード後はオフラインで使えます。', 'Recognizes Chinese, English, and mixed speech. Works offline after download.'],
  ready: ['已就绪', '已就緒', '利用可能', 'Ready'],
  downloadModule: ['下载语音识别模块', '下載語音辨識模組', '音声認識モジュールをダウンロード', 'Download speech recognition module'],
  legacyModule: ['旧版中文包仍保留，请手动下载新版语音识别模块。', '舊版中文套件仍保留，請手動下載新版語音辨識模組。', '旧中国語パックは残っています。新しい音声認識モジュールをダウンロードしてください。', 'Your old Chinese pack is kept. Download the new speech recognition module to continue.'],
  installInSettings: ['请在设置 → 语音中下载语音识别模块。', '請在設定 → 語音中下載語音辨識模組。', '設定 → 音声で音声認識モジュールをダウンロードしてください。', 'Download the speech recognition module in Settings → Speech.'],
  continuousUnavailable: ['连续语音组件不可用，请检查 Sunday 安装。', '連續語音元件無法使用，請檢查 Sunday 安裝。', '連続音声コンポーネントを使えません。Sunday のインストールを確認してください。', 'Continuous speech is unavailable. Check the Sunday installation.'],
  statusIssue: ['暂时无法查询语音识别模块状态。', '暫時無法查詢語音辨識模組狀態。', '音声認識モジュールの状態を確認できません。', 'Could not check speech recognition module status.'],
  cancelRecording: ['已取消录制', '已取消錄製', '入力をキャンセルしました', 'Shortcut recording canceled'],
} as const

type SpeechLabel = keyof typeof labels
const languageIndex = { 'zh-CN': 0, 'zh-TW': 1, ja: 2, en: 3 } as const
export function speechLabel(key: SpeechLabel) {
  return labels[key][languageIndex[uiLanguage.value]]
}
