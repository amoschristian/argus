import { render } from 'preact'
import { App } from './App'
import '@fontsource-variable/inter'
import './app.css'
import { applyTextSize } from './lib/textSize'

applyTextSize()

const root = document.getElementById('app')
if (root) render(<App />, root)
