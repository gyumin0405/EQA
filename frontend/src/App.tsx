import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import Exhibitions from './pages/Exhibitions'
import Curator from './pages/Curator'
import Sources from './pages/Sources'
import Bookmarks from './pages/Bookmarks'
import SeoulMap from './pages/SeoulMap'
import Taste from './pages/Taste'
import { Boundary, Notice, useTitle } from './ui'
import { useSettings } from './settings'

const SCREENS: [RegExp, string][] = [
  [/^\/$/, '전시'],
  [/^\/map/, '지도'],
  [/^\/spaces/, '관심 공간'],
  [/^\/starred/, '관심 전시'],
  [/^\/taste/, '취향'],
  [/^\/curator/, '큐레이터'],
]

export default function App() {
  const location = useLocation()
  const settings = useSettings()
  useTitle(SCREENS.find(([path]) => path.test(location.pathname))?.[1] ?? '없는 화면')
  return (
    <>
      <a className="skip" href="#main">
        본문으로 건너뛰기
      </a>
      <header className="bar">
        <div className="container bar-inner">
          <NavLink to="/" className="wordmark" aria-label="EQA 전시 처음으로">
            EQA
          </NavLink>
          <nav aria-label="화면">
            <NavLink to="/" end>
              전시
            </NavLink>
            <NavLink to="/map">지도</NavLink>
            {!settings.public && <NavLink to="/spaces">관심 공간</NavLink>}
            {!settings.public && <NavLink to="/starred">관심 전시</NavLink>}
            {!settings.public && <NavLink to="/taste">취향</NavLink>}
            <NavLink to="/curator">큐레이터</NavLink>
          </nav>
        </div>
        {settings.public && (
          <p className="demo-note container">
            공개 데모입니다. 미리 모아 둔 서울 전시를 보고, 지도에서 찾고, 큐레이터에게 물어볼 수 있어요.
            큐레이터의 답은 AI(Hermes 에이전트)가 쓰고, 질문 기록은 이 브라우저에만 남습니다
            {settings.questions_per_visitor ? ` · 질문은 한 사람이 하루 ${settings.questions_per_visitor}개까지` : ''}
            {settings.curator_off ? ' · 지금은 큐레이터를 잠시 멈췄습니다' : ''}.
          </p>
        )}
      </header>
      <main id="main" className="container">
        <Boundary resetKey={location.pathname + location.search}>
          <Routes>
            <Route path="/" element={<Exhibitions />} />
            <Route path="/curator" element={<Curator />} />
            <Route path="/curator/:threadId" element={<Curator />} />
            <Route path="/map" element={<SeoulMap />} />
            <Route path="/spaces" element={settings.public ? <Navigate to="/" replace /> : <Sources />} />
            <Route path="/starred" element={settings.public ? <Navigate to="/" replace /> : <Bookmarks />} />
            <Route path="/taste" element={settings.public ? <Navigate to="/" replace /> : <Taste />} />
            <Route path="/sources" element={<Navigate to="/spaces" replace />} />
            <Route path="*" element={<Notice title="없는 화면입니다." action={<NavLink to="/">전시로 가기</NavLink>} />} />
          </Routes>
        </Boundary>
      </main>
    </>
  )
}
