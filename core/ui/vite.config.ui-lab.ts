import { defineConfig } from 'vite'
import base from './vite.config.core-app'
import { resolve } from 'node:path'
import { execFileSync } from 'node:child_process'
export default defineConfig({ ...base, define: { __SUNDAY_UI_REVISION__: JSON.stringify(execFileSync('git',['rev-parse','--short','HEAD'],{encoding:'utf8'}).trim()) }, build: { ...base.build, outDir: resolve(__dirname, 'dist-ui-lab'), rollupOptions: { input: [resolve(__dirname,'ui-lab.html'),resolve(__dirname,'model-lab.html'),resolve(__dirname,'local-model-lab.html'),resolve(__dirname,'pairing-lab.html'),resolve(__dirname,'onboarding-lab.html'),resolve(__dirname,'arrange-lab.html'),resolve(__dirname,'voice-lab.html'),resolve(__dirname,'settings-lab.html')] } } })
