import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { resolve } from 'node:path'

const configRoot = import.meta.dirname
const uiRoot = resolve(configRoot, '../ui')

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: {
      // user:“你来做 UI 吧，以易用/美观为第一性，深度重做”+(移动构建必须打包共享组件及其样式)。
      '@': resolve(uiRoot, 'src'),
      vue: resolve(uiRoot, 'node_modules/vue'),
      'lucide-vue-next': resolve(uiRoot, 'node_modules/lucide-vue-next'),
      '@vue-flow/core': resolve(uiRoot, 'node_modules/@vue-flow/core'),
      '@vue-flow/background': resolve(uiRoot, 'node_modules/@vue-flow/background'),
      '@vue-flow/controls': resolve(uiRoot, 'node_modules/@vue-flow/controls'),
      '@vue-flow/minimap': resolve(uiRoot, 'node_modules/@vue-flow/minimap'),
      '@lamtools/ui': resolve(uiRoot, 'src'),
      '@lamtools/bundled-workflow-ui': resolve(configRoot, '../src/lamtools_core/plugins/bundled/workflow/ui/index.ts'),
      'sodium-native': 'sodium-javascript',
    },
  },
  server: {
    fs: { allow: [resolve(configRoot, '..')] },
  },
  build: {
    target: 'es2022',
    outDir: 'dist',
    emptyOutDir: true,
  },
})
