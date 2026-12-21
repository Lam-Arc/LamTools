import { createApp } from 'vue'
import TrayPanel from '@/tray/TrayPanel.vue'

const host = document.getElementById('tray-app')
if (host) createApp(TrayPanel).mount(host)
