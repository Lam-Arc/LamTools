import { defineConfig } from 'vite';
import vue from '@vitejs/plugin-vue';
import { resolve, relative, isAbsolute } from 'node:path';
import { existsSync, readFileSync } from 'node:fs';

// user:“审查这些工作树，合并进主线” + Keep Android deltas on the existing Android
// build entry. Resolve their imports against the shared UI tree, not a second copy.
function androidSources() {
  const base = resolve(__dirname, 'src')
  return {
    name: 'sunday-android-sources',
    enforce: 'pre' as const,
    load(this: { addWatchFile(file: string): void }, id: string) {
      if (!isAbsolute(id) || id.includes('?') || !/\.(vue|ts|css)$/.test(id)) return null
      const rel = relative(base, id)
      if (rel.startsWith('..') || isAbsolute(rel)) return null
      const override = resolve(__dirname, 'android', rel)
      if (!existsSync(override)) return null
      this.addWatchFile(override)
      return readFileSync(override, 'utf8')
    },
  }
}

export default defineConfig({
  plugins: [androidSources(), vue()],
  define: {
    'import.meta.env.VITE_SUNDAY_REMOTE_BACKEND': JSON.stringify(process.env.SUNDAY_REMOTE_BACKEND ?? ''),
  },
  resolve: {
    alias: {
      '@vue-flow/background': resolve(__dirname, 'node_modules/@vue-flow/background'),
      '@vue-flow/controls': resolve(__dirname, 'node_modules/@vue-flow/controls'),
      '@vue-flow/core': resolve(__dirname, 'node_modules/@vue-flow/core'),
      '@vue-flow/minimap': resolve(__dirname, 'node_modules/@vue-flow/minimap'),
      'lucide-vue-next': resolve(__dirname, 'node_modules/lucide-vue-next'),
      '@': resolve(__dirname, 'src'),
      '@lamtools/bundled-workflow-ui': resolve(
        __dirname,
        '../src/lamtools_core/plugins/bundled/workflow/ui/index.ts',
      ),
    },
  },
  base: './',
  build: {
    outDir: 'dist-android-app',
    emptyOutDir: true,
    chunkSizeWarningLimit: 1000,
    rollupOptions: {
      // Named 'index' so the output is index.html, which Tauri loads by default.
      input: { index: resolve(__dirname, 'index-android.html') },
    },
  },
});
