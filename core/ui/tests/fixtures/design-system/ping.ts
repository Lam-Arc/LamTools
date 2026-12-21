import { createApp, h } from 'vue'
import CorePetEditor from '@/components/CorePetEditor.vue'

const host = document.createElement('div')
host.id = 'ping-fixture'
host.style.cssText = 'position:fixed; inset:0; overflow:auto; background:var(--theme-main-background)'
document.body.append(host)
createApp({ render: () => h(CorePetEditor, { preview: true }) }).mount(host)
