import { BookOpen, Bot, Gauge, Globe, ListChecks, ListTodo, Puzzle } from 'lucide-vue-next'

const icons = {
  checklist: ListChecks,
  resources: Gauge,
  'sub-agents': Bot,
  'web-search': Globe,
  processes: ListTodo,
  rag: BookOpen,
}

// user:“公式化审一遍UI”+(Browser 工具菜单和标签沿用同一个图形，隐藏文字时仍能区分)。
export function workspaceToolIcon(id: string) {
  return Object.hasOwn(icons, id) ? icons[id as keyof typeof icons] : Puzzle
}
