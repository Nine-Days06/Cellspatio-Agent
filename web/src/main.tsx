import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import { isDesktop } from './lib/host'
import './index.css'

// 桌面端去掉 WebView2 自带的浏览器右键菜单；输入框保留原生菜单以便粘贴。
if (isDesktop()) {
  document.addEventListener('contextmenu', (event) => {
    const target = event.target as HTMLElement | null
    const editable = target?.closest('input, textarea, [contenteditable="true"]')
    if (!editable && !event.defaultPrevented) event.preventDefault()
  })
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: 1, refetchOnWindowFocus: false },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
)
