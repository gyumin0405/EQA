import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import 'pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css'
import './styles/common.css'
import './styles/swiss.css'
import App from './App'

// The desktop launcher adds ?build=<n> so a new build is never answered from the browser's cache.
const opened = new URL(window.location.href)
if (opened.searchParams.has('build')) {
  opened.searchParams.delete('build')
  window.history.replaceState(null, '', opened.pathname + opened.search + opened.hash)
}

const queries = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000, retry: 1 } } })

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queries}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
