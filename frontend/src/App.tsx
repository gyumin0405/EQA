import { Navigate, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import Exhibitions from './pages/Exhibitions'
import Curator from './pages/Curator'
import Sources from './pages/Sources'
import Bookmarks from './pages/Bookmarks'
import SeoulMap from './pages/SeoulMap'
import Taste from './pages/Taste'
import { Boundary, Notice, useTitle } from './ui'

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
            <NavLink to="/spaces">관심 공간</NavLink>
            <NavLink to="/starred">관심 전시</NavLink>
            <NavLink to="/taste">취향</NavLink>
            <NavLink to="/curator">큐레이터</NavLink>
          </nav>
        </div>
      </header>
      <main id="main" className="container">
        <Boundary resetKey={location.pathname + location.search}>
          <Routes>
            <Route path="/" element={<Exhibitions />} />
            <Route path="/curator" element={<Curator />} />
            <Route path="/curator/:threadId" element={<Curator />} />
            <Route path="/map" element={<SeoulMap />} />
            <Route path="/spaces" element={<Sources />} />
            <Route path="/starred" element={<Bookmarks />} />
            <Route path="/taste" element={<Taste />} />
            <Route path="/sources" element={<Navigate to="/spaces" replace />} />
            <Route path="*" element={<Notice title="없는 화면입니다." action={<NavLink to="/">전시로 가기</NavLink>} />} />
          </Routes>
        </Boundary>
      </main>
    </>
  )
}
