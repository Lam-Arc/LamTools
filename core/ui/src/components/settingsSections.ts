
import { t } from '@/i18n/index.ts'
/**
 * 设置 / 插件的分区清单与图标映射 — 唯一权威来源。
 *
 * SettingsShell 的内置导航和 LamToolsApp 的「会话栏当侧栏」竖排导航都从
 * 这里取同一份清单，保证两边永远一致。icon 字段填键名，渲染为 lucide 矢量。
 */
import {
  Activity,
  AppWindow,
  AudioLines,
  Bell,
  Bot,
  Braces,
  Brain,
  Brush,
  Circle,
  Database,
  Eye,
  FileCode2,
  Folder,
  Globe,
  Image as ImageIcon,
  Info,
  Layers,
  ListChecks,
  Lock,
  Palette,
  Plug,
  Puzzle,
  Scale,
  Search,
  Server,
  Smartphone,
  Settings2,
  Sparkles,
  UsersRound,
  Wand2,
  type LucideIcon,
} from 'lucide-vue-next'

export interface SettingsSection {
  id: string
  label: string
  icon?: string
  description?: string
}

/** 设置分区图标注册表：未注册的键回退到圆点。 */
const ICON_MAP: Record<string, LucideIcon> = {
  activity: Activity,
  'app-window': AppWindow,
  audio: AudioLines,
  bell: Bell,
  bot: Bot,
  braces: Braces,
  brain: Brain,
  brush: Brush,
  database: Database,
  eye: Eye,
  'file-code': FileCode2,
  folder: Folder,
  globe: Globe,
  image: ImageIcon,
  info: Info,
  layers: Layers,
  'list-checks': ListChecks,
  lock: Lock,
  palette: Palette,
  puzzle: Puzzle,
  plug: Plug,
  scale: Scale,
  search: Search,
  server: Server,
  smartphone: Smartphone,
  settings: Settings2,
  sparkles: Sparkles,
  users: UsersRound,
  wand: Wand2,
}

export function settingsSectionIcon(icon: string | undefined): LucideIcon | null {
  if (!icon) return null
  return ICON_MAP[icon.toLowerCase()] || null
}

export const CORE_SETTINGS_SECTIONS: SettingsSection[] = [
  { id: 'models', get label() { return t("模型与供应商") }, icon: 'database' },
  // 通用 sits second on purpose: the settings page still opens on 模型与供应商,
  // and this pane is a rarely-touched system surface rather than the landing view.
  { id: 'general', get label() { return t("通用") }, icon: 'settings' },
  // user:“把 TTS 和 stt 的 UI 做好，放进设置页”+(在同一处找到本地朗读、音色和语音输入)。
  { id: 'speech', get label() { return t("语音") }, icon: 'audio' },
  // user:“手机端保证简单可靠易用”+(设备连接不能只藏在桌面竖栏；手机设置里给一个
  // 明确入口，才能看到配对、连接状态和后台保活开关)。
  { id: 'account', get label() { return t("设备连接") }, icon: 'smartphone' },
  // user:“桌宠设置：在设置里单独放一份，并持久化”+(桌宠不再只能从覆盖层/右键进入)
  { id: 'pet', get label() { return t("桌宠") }, icon: 'bot' },
  { id: 'appearance', get label() { return t("界面") }, icon: 'palette' },
  { id: 'loadtools', get label() { return t("工具模式") }, icon: 'list-checks' },
  { id: 'permissions', get label() { return t("权限") }, icon: 'lock' },
  { id: 'agents', get label() { return t("上下文") }, icon: 'file-code' },
  { id: 'subagent', label: 'Sub agent', icon: 'bot' },
  { id: 'about', get label() { return t("关于与更新") }, icon: 'info' },
]

/** Both the embedded and the host's left navigation share the same availability. */
export function coreSettingsSectionsForPlatform(platform: string): SettingsSection[] {
  return CORE_SETTINGS_SECTIONS.filter(section => {
    if (section.id === 'speech') return platform === 'windows'
    if (section.id === 'pet') return platform !== 'mobile'
    return true
  })
}

export const PLUGIN_SHELL_SECTIONS: SettingsSection[] = [
  { id: 'plugins', get label() { return t("插件") }, icon: 'puzzle' },
  { id: 'skills', get label() { return t("技能") }, icon: 'sparkles' },
  { id: 'hooks', get label() { return t("钩子") }, icon: 'plug' },
]

export const PROJECT_SETTINGS_SECTIONS: SettingsSection[] = [
  { id: 'project', get label() { return t("项目") }, icon: 'folder' },
  { id: 'subagent', label: 'Sub agent', icon: 'bot' },
]
