import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { NavIcon } from './components/NavIcon'
import { AlbumsPage } from './pages/AlbumsPage'
import { FavoritesPage } from './pages/FavoritesPage'
import { LibraryPage } from './pages/LibraryPage'
import { MapPage } from './pages/MapPageClean'
import { PageBackground, PageBackgroundControl } from './components/PageBackground'
import { PlacesPage } from './pages/PlacesPage'
import { SettingsPage } from './pages/SettingsPage'
import { TagsPage } from './pages/TagsPage'
import { DuplicatesPage } from './pages/DuplicatesPage'
import { SemanticSearchPage } from './pages/SemanticSearchPage'
import { TimelinePage } from './pages/TimelinePage'
import { TripsPage } from './pages/TripsPage'

type View =
  | 'library'
  | 'timeline'
  | 'places'
  | 'map'
  | 'trips'
  | 'albums'
  | 'tags'
  | 'duplicates'
  | 'search'
  | 'favorites'
  | 'settings'

interface Route {
  view: View
  id: number | null
}

const NAV: { view: View; label: string }[] = [
  { view: 'library', label: '照片库' },
  { view: 'timeline', label: '时间线' },
  { view: 'map', label: '地图' },
  { view: 'trips', label: '旅行' },
  { view: 'albums', label: '相册' },
  { view: 'tags', label: '标签' },
  { view: 'search', label: '语义搜索' },
  { view: 'duplicates', label: '查重' },
  { view: 'favorites', label: '收藏' },
  { view: 'settings', label: '设置' },
]

const DETAIL_VIEWS: View[] = ['places', 'trips', 'albums', 'map']

function parseId(parts: string[]): number | null {
  if (parts.length < 2) return null
  const candidate = Number(parts[1])
  return Number.isInteger(candidate) && candidate > 0 ? candidate : null
}

function routeFromHash(hash: string): Route {
  const rawPath = hash.replace(/^#\/?/, '').split('?')[0]
  const parts = rawPath.split('/').filter(Boolean)
  const head = (parts[0] ?? '').toLowerCase()
  const known: View[] = [
    'library',
    'timeline',
    'places',
    'map',
    'trips',
    'albums',
    'tags',
    'duplicates',
    'search',
    'favorites',
    'settings',
  ]
  const view = (known as string[]).includes(head) ? (head as View) : 'library'
  return { view, id: DETAIL_VIEWS.includes(view) ? parseId(parts) : null }
}

function routeKey(route: Route): string {
  return route.view + (route.id === null ? '' : `/${route.id}`)
}

export default function App() {
  const [route, setRoute] = useState<Route>(() => routeFromHash(window.location.hash))
  const [mountedViews, setMountedViews] = useState<View[]>(() => [
    routeFromHash(window.location.hash).view,
  ])
  const scrollPositions = useRef<Record<View, number>>({
    library: 0,
    timeline: 0,
    places: 0,
    map: 0,
    trips: 0,
    albums: 0,
    tags: 0,
    duplicates: 0,
    search: 0,
    favorites: 0,
    settings: 0,
  })
  const routeRef = useRef(route)
  const [photoLayout, setPhotoLayout] = useState<'masonry' | 'grid' | 'large' | 'theater'>(() => {
    try {
      const saved = window.localStorage.getItem('photolibrary.photoLayout')
      return saved === 'grid' || saved === 'large' || saved === 'theater' ? saved : 'masonry'
    } catch {
      return 'masonry'
    }
  })
  const [theme, setTheme] = useState<'light' | 'dark'>(() => {
    try {
      const saved = window.localStorage.getItem('photolibrary.theme')
      if (saved === 'dark' || saved === 'light') return saved
      return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
    } catch {
      return 'light'
    }
  })

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    try {
      window.localStorage.setItem('photolibrary.theme', theme)
    } catch {
      // ignore storage failures
    }
  }, [theme])

  useEffect(() => {
    try {
      window.localStorage.setItem('photolibrary.photoLayout', photoLayout)
    } catch {
      // ignore storage failures
    }
  }, [photoLayout])
  const activeView: View = route.view === 'places' && route.id !== null ? 'map' : route.view

  useEffect(() => {
    const handleHashChange = () => {
      const next = routeFromHash(window.location.hash)
      const previous = routeRef.current
      if (routeKey(next) === routeKey(previous)) return
      if (!(previous.view === next.view && previous.id !== null)) {
        scrollPositions.current[previous.view] = window.scrollY
      }
      routeRef.current = next
      setRoute(next)
      setMountedViews((current) =>
        current.includes(next.view) ? current : [...current, next.view],
      )
    }
    window.addEventListener('hashchange', handleHashChange)
    window.addEventListener('popstate', handleHashChange)
    return () => {
      window.removeEventListener('hashchange', handleHashChange)
      window.removeEventListener('popstate', handleHashChange)
    }
  }, [])

  useEffect(() => {
    // Places and Map are one interface now: legacy #/places redirects to the map.
    if (route.view === 'places' && route.id === null) {
      window.location.hash = '#/map'
    }
  }, [route])

  useLayoutEffect(() => {
    if (route.id !== null) {
      window.scrollTo(0, 0)
      return
    }
    window.scrollTo(0, scrollPositions.current[route.view])
  }, [route])

  const activeLabel = NAV.find((item) => item.view === activeView)?.label ?? '照片库'

  return (
    <div className={`app-shell photo-layout-${photoLayout}`}>
      <PageBackground />
      <header className="site-header">
        <div className="header-start">
          <button
            type="button"
            className="brand-button"
            onClick={() => { window.location.hash = '#/library' }}
            aria-label="回到照片库"
          >
            <span className="brand-mark" aria-hidden="true">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                <rect x="3" y="4.5" width="18" height="15" rx="2.6" />
                <circle cx="8.5" cy="10" r="1.7" />
                <path d="m21 15.5-4.5-4.5L9 19.5" />
              </svg>
            </span>
            <span className="brand">PhotoLibrary</span>
          </button>
          <nav className="history-nav" aria-label="历史导航">
            <button type="button" className="history-button" onClick={() => window.history.back()} aria-label="后退" title="后退">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M15 18l-6-6 6-6" /></svg>
            </button>
            <button type="button" className="history-button" onClick={() => window.history.forward()} aria-label="前进" title="前进">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M9 18l6-6-6-6" /></svg>
            </button>
          </nav>
          <span className="header-divider" aria-hidden="true" />
          <span className="header-breadcrumb">{activeLabel}</span>
        </div>
        <div className="header-end">
          <PageBackgroundControl />
          <div className="header-tools theme-tools" role="group" aria-label="主题">
            <button
              type="button"
              className="theme-toggle-button"
              aria-label={theme === 'dark' ? '切换为浅色模式' : '切换为深色模式'}
              title={theme === 'dark' ? '切换为浅色模式' : '切换为深色模式'}
              aria-pressed={theme === 'dark'}
              onClick={() => setTheme((current) => (current === 'dark' ? 'light' : 'dark'))}
            >
              {theme === 'dark' ? (
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><circle cx="12" cy="12" r="4.2" /><path d="M12 3v2M12 19v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M3 12h2M19 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></svg>
              ) : (
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M20.5 14.6A8.6 8.6 0 0 1 9.4 3.5a8.6 8.6 0 1 0 11.1 11.1Z" /></svg>
              )}
              <span className="layout-toggle-label">{theme === 'dark' ? '浅色' : '深色'}</span>
            </button>
          </div>
          <div className="header-tools" role="group" aria-label="照片布局">
            <button
              type="button"
              className={`layout-toggle-button${photoLayout === 'masonry' ? ' layout-toggle-active' : ''}`}
              aria-pressed={photoLayout === 'masonry'}
              aria-label="瀑布流"
              title="瀑布流：自然比例大图"
              onClick={() => setPhotoLayout('masonry')}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="3" y="3" width="7" height="10" rx="1.5" /><rect x="14" y="3" width="7" height="6" rx="1.5" /><rect x="3" y="16" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /></svg>
              <span className="layout-toggle-label">瀑布流</span>
            </button>
            <button
              type="button"
              className={`layout-toggle-button${photoLayout === 'grid' ? ' layout-toggle-active' : ''}`}
              aria-pressed={photoLayout === 'grid'}
              aria-label="网格"
              title="网格：紧凑方形裁切"
              onClick={() => setPhotoLayout('grid')}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /></svg>
              <span className="layout-toggle-label">网格</span>
            </button>
            <button
              type="button"
              className={`layout-toggle-button${photoLayout === 'large' ? ' layout-toggle-active' : ''}`}
              aria-pressed={photoLayout === 'large'}
              aria-label="大图"
              title="大图：两列沉浸浏览"
              onClick={() => setPhotoLayout('large')}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="2.5" y="4" width="19" height="7.5" rx="1.6" /><rect x="2.5" y="13.5" width="19" height="6.5" rx="1.6" /></svg>
              <span className="layout-toggle-label">大图</span>
            </button>
            <button
              type="button"
              className={`layout-toggle-button${photoLayout === 'theater' ? ' layout-toggle-active' : ''}`}
              aria-pressed={photoLayout === 'theater'}
              aria-label="剧院"
              title="剧院：暗色沉浸单列大图"
              onClick={() => setPhotoLayout('theater')}
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="2.5" y="4.5" width="19" height="12" rx="1.8" /><path d="M8 20h8M12 16.5V20" /></svg>
              <span className="layout-toggle-label">剧院</span>
            </button>
          </div>
          <span className="header-label">本地照片库 · Local First</span>
        </div>
      </header>
      <div className="library-layout">
        <aside className="sidebar">
          <nav className="side-nav" aria-label="主导航">
            {NAV.map((item) => (
              <a
                key={item.view}
                href={`#/${item.view}`}
                className={item.view === activeView ? 'nav-active' : 'nav-link'}
                aria-current={item.view === activeView ? 'page' : undefined}
              >
                <NavIcon view={item.view} />
                <span>{item.label}</span>
              </a>
            ))}
          </nav>
          <div className="sidebar-foot">
            <span className="status-dot" aria-hidden="true" />
            <div>
              <strong>本地图库</strong>
              <small>数据仅存本机 · Local First</small>
            </div>
          </div>
        </aside>

        {mountedViews.includes('library') && (
          <div className="tab-panel" hidden={route.view !== 'library'}>
            <LibraryPage active={route.view === 'library'} photoLayout={photoLayout} />
          </div>
        )}
        {mountedViews.includes('timeline') && (
          <div className="tab-panel" hidden={route.view !== 'timeline'}>
            <TimelinePage active={route.view === 'timeline'} />
          </div>
        )}
        {mountedViews.includes('places') && (
          <div className="tab-panel" hidden={route.view !== 'places'}>
            <PlacesPage active={route.view === 'places'} placeId={route.view === 'places' ? route.id : null} />
          </div>
        )}
        {mountedViews.includes('map') && (
          <div className="tab-panel" hidden={route.view !== 'map'}>
            <MapPage active={route.view === 'map'} provinceAdcode={route.view === 'map' ? route.id : null} />
          </div>
        )}
        {mountedViews.includes('trips') && (
          <div className="tab-panel" hidden={route.view !== 'trips'}>
            <TripsPage active={route.view === 'trips'} tripId={route.view === 'trips' ? route.id : null} />
          </div>
        )}
        {mountedViews.includes('albums') && (
          <div className="tab-panel" hidden={route.view !== 'albums'}>
            <AlbumsPage active={route.view === 'albums'} albumId={route.view === 'albums' ? route.id : null} />
          </div>
        )}
        {mountedViews.includes('tags') && (
          <div className="tab-panel" hidden={route.view !== 'tags'}>
            <TagsPage active={route.view === 'tags'} />
          </div>
        )}
        {mountedViews.includes('duplicates') && (
          <div className="tab-panel" hidden={route.view !== 'duplicates'}>
            <DuplicatesPage active={route.view === 'duplicates'} />
          </div>
        )}
        {mountedViews.includes('search') && (
          <div className="tab-panel" hidden={route.view !== 'search'}>
            <SemanticSearchPage active={route.view === 'search'} />
          </div>
        )}
        {mountedViews.includes('favorites') && (
          <div className="tab-panel" hidden={route.view !== 'favorites'}>
            <FavoritesPage active={route.view === 'favorites'} />
          </div>
        )}
        {mountedViews.includes('settings') && (
          <div className="tab-panel" hidden={route.view !== 'settings'}>
            <SettingsPage active={route.view === 'settings'} />
          </div>
        )}
      </div>
    </div>
  )
}