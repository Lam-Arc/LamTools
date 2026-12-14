/**
 * 工作区注入口（V2-C2）。
 *
 * 说明：
 * (旧的注入键长在已下线的旧内核里，随它一起下线；
 *  这里提供同义的注入键，内容组件靠它拿控制器，不需要知道控制器在哪儿创建。)
 */
import { hasInjectionContext, inject, type InjectionKey } from 'vue'
import type { WorkspaceController } from './types'

export const WorkspaceKey: InjectionKey<WorkspaceController> = Symbol('workspace')

export function useOptionalWorkspace(): WorkspaceController | null {
  return hasInjectionContext() ? inject(WorkspaceKey, null) : null
}
