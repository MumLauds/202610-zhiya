import { createApp } from 'vue'
import App from './App.vue'
import PublicEntry from './PublicEntry.vue'
import { initUiSounds } from '../src/utils/uiSound'
import './style.css'

const app = createApp(import.meta.env.MODE === 'public' ? PublicEntry : App)
app.onUnmount(initUiSounds())
app.mount('#app')
