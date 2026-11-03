import { Link, useSearchParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { Notice } from '../ui'
import ExhibitionSheet from './ExhibitionSheet'
import { GridSkeleton, hrefWith, PosterCard } from './Exhibitions'

const EAGER = 6

/** Exhibitions the user starred in a detail sheet, the latest star first; ended ones stay until unstarred. */
export default function Bookmarks() {
  const [params, setParams] = useSearchParams()
  const open = Number(params.get('e')) || null
  const list = useQuery({ queryKey: ['bookmarks'], queryFn: api.bookmarks })
  const set = (id: number | null) => {
    const next = new URLSearchParams(params)
    if (id) next.set('e', String(id))
    else next.delete('e')
    setParams(next)
  }

  return (
    <section className="exhibitions" aria-labelledby="bookmarks-title">
      <div className="page-head">
        <h1 id="bookmarks-title">관심 전시</h1>
        <p className="muted">전시 상세에서 별을 누른 전시입니다. 별을 다시 누르면 빠집니다.</p>
      </div>

      <div aria-busy={list.isPending}>
        {list.isPending && <GridSkeleton />}
        {list.isError && (
          <Notice
            title="관심 전시를 불러오지 못했습니다."
            action={
              <button type="button" className="button" onClick={() => list.refetch()}>
                다시 불러오기
              </button>
            }
          >
            앱 서버가 꺼져 있을 수 있습니다. ({list.error.message})
          </Notice>
        )}
        {list.isSuccess && list.data.length === 0 && (
          <Notice title="아직 관심 전시가 없습니다." action={<Link to="/">전시 둘러보기</Link>}>
            전시를 열어 제목 옆의 별을 누르면 이곳에 모입니다.
          </Notice>
        )}
        {list.isSuccess && list.data.length > 0 && (
          <>
            <p className="result-count" aria-live="polite">
              <span className="num">{list.data.length}</span>개
            </p>
            <ul className="grid">
              {list.data.map((item, i) => (
                <PosterCard key={item.id} item={item} eager={i < EAGER} href={hrefWith(params, item.id)} onOpen={() => set(item.id)} />
              ))}
            </ul>
          </>
        )}
      </div>

      {open && <ExhibitionSheet id={open} onClose={() => set(null)} />}
    </section>
  )
}
