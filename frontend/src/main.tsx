import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
// 按原 index.css 书写顺序引入（base 最先、utilities 最后，保证 CSS 层叠零变化）
import './styles/base.css'
import './styles/layout.css'
import './styles/home.css'
import './styles/stock.css'
import './styles/screener.css'
import './styles/report.css'
import './styles/morning-etf.css'
import './styles/tail-microdragon.css'
import './styles/emotion-risk.css'
import './styles/state.css'
import './styles/e3.css'
import './styles/utilities.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
