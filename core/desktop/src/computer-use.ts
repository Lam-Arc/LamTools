/**
 * Computer Use 覆盖层入口：只做显示和停止入口，业务状态全部来自后端。
 */
import { createApp, h } from 'vue'
import '@/styles/variables.css'
import { useOverlayTheme } from '@/pet/ui/overlayTheme'
import ComputerUseOverlay from '@/computerUse/ComputerUseOverlay.vue'

const host = document.getElementById('computer-use-app')
if (host) {
  document.title = 'Sunday Computer Use · mounting'
  try {
    createApp({
      setup() {
        useOverlayTheme()
        return () => h(ComputerUseOverlay)
      },
    }).mount(host)
    document.title = 'Sunday Computer Use · mounted'
  } catch (error) {
    document.title = `Sunday Computer Use · mount failed: ${
      error instanceof Error ? error.message : String(error)
    }`
  }
}
