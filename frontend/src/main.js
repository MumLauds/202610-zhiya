import { createApp } from 'vue'
import App from './App.vue'
import { initUiSounds } from './utils/uiSound'
import './styles/app.css'

const app = createApp(App)
app.onUnmount(initUiSounds())
app.mount('#app')
