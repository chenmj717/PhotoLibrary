import { useCallback, useMemo, useRef, useState } from 'react'
import { useWheelZoom } from '../hooks/useWheelZoom'
import { PhotoStack } from './PhotoStack'
import type { MapCover, MapRegion, MapRegionPlace } from '../types/map'

interface CountryPlaceEntry extends MapRegionPlace {
  regionName: string | null
}

interface CountryGroup {
  key: string
  displayName: string
  isChina: boolean
  photoCount: number
  regionCount: number
  placeCount: number
  latitude: number | null
  longitude: number | null
  covers: MapCover[]
  regions: MapRegion[]
  places: CountryPlaceEntry[]
}

const WORLD_W = 1000
const WORLD_H = 500

// Clean, lightweight simplified continent silhouettes in equirectangular 1000x500 space
// x = (lon + 180) / 360 * 1000, y = (90 - lat) / 180 * 500
const CONTINENT_PATHS: { id: string; d: string }[] = [
  // North America
  {
    id: 'na',
    d: 'M 68 72 L 138 58 L 218 64 L 274 88 L 316 118 L 298 156 L 266 184 L 246 218 L 268 238 L 254 246 L 222 222 L 194 196 L 166 154 L 136 126 L 94 108 Z',
  },
  // Greenland
  {
    id: 'gl',
    d: 'M 338 36 L 418 32 L 434 62 L 386 86 L 344 74 Z',
  },
  // South America
  {
    id: 'sa',
    d: 'M 272 248 L 318 256 L 366 292 L 358 344 L 324 398 L 296 436 L 282 426 L 284 366 L 266 306 Z',
  },
  // Eurasia
  {
    id: 'eu-asia',
    d: 'M 468 96 L 512 72 L 584 58 L 696 54 L 826 68 L 916 92 L 886 132 L 848 164 L 822 198 L 786 226 L 752 242 L 716 216 L 686 238 L 656 206 L 614 214 L 588 184 L 552 164 L 516 156 L 472 146 L 458 122 Z',
  },
  // UK & Ireland
  {
    id: 'uk',
    d: 'M 468 98 L 482 94 L 486 112 L 470 114 Z',
  },
  // Japan Archipelago
  {
    id: 'jp',
    d: 'M 872 138 L 888 144 L 882 164 L 866 172 L 862 158 Z',
  },
  // SE Asia / Indonesia
  {
    id: 'sea',
    d: 'M 768 248 L 812 254 L 856 266 L 846 278 L 792 272 L 762 260 Z',
  },
  // Africa
  {
    id: 'af',
    d: 'M 456 164 L 526 158 L 582 182 L 608 232 L 592 292 L 564 358 L 534 382 L 508 352 L 498 288 L 452 238 L 444 196 Z',
  },
  // Australia & NZ
  {
    id: 'au',
    d: 'M 796 312 L 868 308 L 904 342 L 892 384 L 832 388 L 792 358 Z M 934 388 L 952 408 L 938 416 L 924 398 Z',
  },
]

function projectWorld(lon: number, lat: number): { x: number; y: number } {
  return {
    x: ((lon + 180) / 360) * WORLD_W,
    y: ((90 - lat) / 180) * WORLD_H,
  }
}

function normalizeCountryKey(raw: string | null | undefined): { key: string; displayName: string; isChina: boolean } {
  const trimmed = (raw ?? '').trim()
  if (!trimmed) return { key: 'unknown', displayName: '未标注国家', isChina: false }
  const lower = trimmed.toLowerCase()
  if (lower === 'china' || trimmed === '中国' || trimmed === '中华人民共和国') {
    return { key: 'china', displayName: '中国', isChina: true }
  }
  if (lower === 'japan' || trimmed === '日本') {
    return { key: 'japan', displayName: '日本', isChina: false }
  }
  return { key: lower, displayName: trimmed, isChina: false }
}

export function WorldFootprintStage({
  regions,
  onOpenChinaMap,
}: {
  regions: MapRegion[]
  onOpenChinaMap: () => void
}) {
  const [selectedCountryKey, setSelectedCountryKey] = useState<string | null>(null)
  const [selectedRegionFilter, setSelectedRegionFilter] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const dragRef = useRef<{ startX: number; startY: number; panX: number; panY: number } | null>(null)
  const movedRef = useRef(false)
  const surfaceRef = useRef<HTMLDivElement | null>(null)
  const wheelRef = useWheelZoom<HTMLDivElement>((delta) =>
    setZoom((z) => Math.max(1, Math.min(5, z + delta * 0.4))),
  )
  const setWorldSurface = useCallback(
    (node: HTMLDivElement | null) => {
      surfaceRef.current = node
      wheelRef(node)
    },
    [wheelRef],
  )

  const countries = useMemo<CountryGroup[]>(() => {
    const map = new Map<string, CountryGroup>()
    for (const region of regions) {
      const norm = normalizeCountryKey(region.country ?? '中国')
      let group = map.get(norm.key)
      if (!group) {
        group = {
          key: norm.key,
          displayName: norm.displayName,
          isChina: norm.isChina,
          photoCount: 0,
          regionCount: 0,
          placeCount: 0,
          latitude: null,
          longitude: null,
          covers: [],
          regions: [],
          places: [],
        }
        map.set(norm.key, group)
      }
      group.photoCount += region.photo_count
      group.regionCount += 1
      group.placeCount += region.place_count
      group.regions.push(region)
      for (const place of region.places) {
        group.places.push({
          ...place,
          regionName: region.region || region.key,
        })
      }
      for (const cover of region.covers) {
        if (group.covers.length < 3 && !group.covers.some((c) => c.thumbnail_url === cover.thumbnail_url)) {
          group.covers.push(cover)
        }
      }
    }

    for (const group of map.values()) {
      group.places.sort((a, b) => b.photo_count - a.photo_count || a.name.localeCompare(b.name))
      const coords = group.regions.filter((r) => r.latitude !== null && r.longitude !== null)
      if (coords.length > 0) {
        group.latitude = coords.reduce((sum, r) => sum + (r.latitude as number), 0) / coords.length
        group.longitude = coords.reduce((sum, r) => sum + (r.longitude as number), 0) / coords.length
      }
    }

    return Array.from(map.values()).sort((a, b) => b.photoCount - a.photoCount)
  }, [regions])

  const activeCountry = useMemo(
    () => (selectedCountryKey ? countries.find((c) => c.key === selectedCountryKey) ?? null : null),
    [countries, selectedCountryKey],
  )

  const viewBox = useMemo(() => {
    if (activeCountry && activeCountry.longitude !== null && activeCountry.latitude !== null) {
      const center = projectWorld(activeCountry.longitude, activeCountry.latitude)
      const baseW = activeCountry.isChina ? 260 : 180
      const baseH = activeCountry.isChina ? 130 : 90
      const w = baseW / zoom
      const h = baseH / zoom
      const x = Math.max(0, Math.min(WORLD_W - w, center.x - w / 2 + pan.x))
      const y = Math.max(0, Math.min(WORLD_H - h, center.y - h / 2 + pan.y))
      return { x, y, width: w, height: h }
    }
    const width = WORLD_W / zoom
    const height = WORLD_H / zoom
    const x = Math.max(0, Math.min(WORLD_W - width, (WORLD_W - width) / 2 + pan.x))
    const y = Math.max(0, Math.min(WORLD_H - height, (WORLD_H - height) / 2 + pan.y))
    return { x, y, width, height }
  }, [activeCountry, zoom, pan])

  const selectCountry = (key: string | null) => {
    setSelectedCountryKey(key)
    setSelectedRegionFilter(null)
    setZoom(1)
    setPan({ x: 0, y: 0 })
  }

  const filteredCountryPlaces = useMemo(() => {
    if (!activeCountry) return []
    if (!selectedRegionFilter) return activeCountry.places
    return activeCountry.places.filter(
      (p) => (p.regionName || p.city || '其他地区') === selectedRegionFilter,
    )
  }, [activeCountry, selectedRegionFilter])

  const totalWorldPhotos = countries.reduce((sum, c) => sum + c.photoCount, 0)
  const totalWorldRegions = countries.reduce((sum, c) => sum + c.regionCount, 0)

  return (
    <div className="world-stage">
      <div className="footprint-summary world-summary" aria-label="全球足迹总览">
        <div>
          <span className="footprint-kicker">
            {activeCountry ? 'COUNTRY FOOTPRINT · 国家与地区下钻' : 'WORLD FOOTPRINT · 全球足迹'}
          </span>
          <strong>
            {activeCountry
              ? `${activeCountry.displayName} · ${activeCountry.regionCount} 个省州/地区 · ${activeCountry.placeCount} 个地点`
              : `已点亮 ${countries.length} 个国家/地区 · ${totalWorldRegions} 个省州`}
          </strong>
          <p>
            {activeCountry
              ? `共 ${activeCountry.photoCount.toLocaleString()} 张照片 · 点击标记直接进入地点照片流`
              : `累计 ${totalWorldPhotos.toLocaleString()} 张定位照片 · 点击国家标记或下方卡片逐级下钻`}
          </p>
        </div>
        <div className="world-summary-actions">
          {activeCountry && (
            <button type="button" className="button-secondary" onClick={() => selectCountry(null)}>
              ← 返回全球总览
            </button>
          )}
          {activeCountry?.isChina && (
            <button type="button" className="button-primary" onClick={onOpenChinaMap}>
              进入中国省级精细地图 →
            </button>
          )}
        </div>
      </div>

      {activeCountry && activeCountry.regions.length > 1 && (
        <div className="world-region-chips" role="group" aria-label="按省州或地区筛选">
          <button
            type="button"
            className={`city-chip${selectedRegionFilter === null ? ' city-chip-active' : ''}`}
            onClick={() => setSelectedRegionFilter(null)}
          >
            全部地区 <span>{activeCountry.photoCount}</span>
          </button>
          {activeCountry.regions.map((region) => {
            const label = region.region || region.key
            return (
              <button
                key={region.key}
                type="button"
                className={`city-chip${selectedRegionFilter === label ? ' city-chip-active' : ''}`}
                onClick={() => setSelectedRegionFilter(selectedRegionFilter === label ? null : label)}
              >
                {label} <span>{region.photo_count}</span>
              </button>
            )
          })}
        </div>
      )}

      <div
        ref={setWorldSurface}
        className="world-map-card"
        onPointerDown={(event) => {
          dragRef.current = { startX: event.clientX, startY: event.clientY, panX: pan.x, panY: pan.y }
          movedRef.current = false
        }}
        onPointerMove={(event) => {
          const drag = dragRef.current
          const rect = surfaceRef.current?.getBoundingClientRect()
          if (!drag || !rect) return
          if (Math.abs(event.clientX - drag.startX) > 3 || Math.abs(event.clientY - drag.startY) > 3) {
            movedRef.current = true
          }
          const dx = ((event.clientX - drag.startX) / rect.width) * viewBox.width
          const dy = ((event.clientY - drag.startY) / rect.height) * viewBox.height
          setPan({ x: drag.panX - dx, y: drag.panY - dy })
        }}
        onPointerUp={() => { dragRef.current = null }}
        onPointerCancel={() => { dragRef.current = null }}
      >
        <div className="map-zoom-controls world-zoom-controls" role="group" aria-label="世界地图缩放">
          <button type="button" onClick={() => setZoom((z) => Math.max(1, z - 0.5))}>−</button>
          <span className="map-zoom-label">{zoom.toFixed(1)}×</span>
          <button type="button" onClick={() => setZoom((z) => Math.min(5, z + 0.5))}>＋</button>
          <button type="button" className="map-zoom-reset" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }) }}>重置</button>
        </div>

        <svg
          className="world-svg"
          viewBox={`${viewBox.x} ${viewBox.y} ${viewBox.width} ${viewBox.height}`}
          preserveAspectRatio="xMidYMid meet"
        >
          <rect x={0} y={0} width={WORLD_W} height={WORLD_H} className="world-ocean" />
          {[-60, -30, 0, 30, 60].map((lat) => {
            const y = ((90 - lat) / 180) * WORLD_H
            return (
              <line
                key={`lat-${lat}`}
                x1={0}
                y1={y}
                x2={WORLD_W}
                y2={y}
                className={lat === 0 ? 'world-equator' : 'world-graticule'}
              />
            )
          })}
          {[-120, -60, 0, 60, 120].map((lon) => {
            const x = ((lon + 180) / 360) * WORLD_W
            return <line key={`lon-${lon}`} x1={x} y1={0} x2={x} y2={WORLD_H} className="world-graticule" />
          })}

          {CONTINENT_PATHS.map((continent) => (
            <path key={continent.id} d={continent.d} className="world-land" />
          ))}

          {!activeCountry &&
            countries.map((country) => {
              if (country.longitude === null || country.latitude === null) return null
              const pt = projectWorld(country.longitude, country.latitude)
              const radius = Math.min(18, 5 + Math.sqrt(country.photoCount) * 0.25)
              return (
                <g
                  key={country.key}
                  className="world-country-pin"
                  onClick={(event) => {
                    event.stopPropagation()
                    if (!movedRef.current) selectCountry(country.key)
                  }}
                >
                  <circle cx={pt.x} cy={pt.y} r={radius * 1.45} className="footprint-halo" />
                  <circle cx={pt.x} cy={pt.y} r={Math.max(4, radius * 0.55)} className="world-pin-core" />
                  <text x={pt.x} y={pt.y - Math.max(8, radius * 0.75)} textAnchor="middle" className="world-pin-label">
                    {country.displayName} · {country.photoCount}
                  </text>
                </g>
              )
            })}

          {activeCountry &&
            filteredCountryPlaces.map((place) => {
              if (place.longitude === null || place.latitude === null) return null
              const pt = projectWorld(place.longitude, place.latitude)
              const scale = Math.max(0.28, viewBox.width / WORLD_W)
              return (
                <g
                  key={place.place_id}
                  className="world-place-pin"
                  onClick={(event) => {
                    event.stopPropagation()
                    if (!movedRef.current) window.location.hash = `#/places/${place.place_id}`
                  }}
                >
                  <circle cx={pt.x} cy={pt.y} r={8 * scale} className="footprint-halo" />
                  <circle cx={pt.x} cy={pt.y} r={3.6 * scale} className="world-pin-core" />
                  <text
                    x={pt.x + 5.5 * scale}
                    y={pt.y - 3 * scale}
                    style={{ fontSize: `${Math.max(2.6, 10.5 * scale)}px`, strokeWidth: `${Math.max(0.6, 2.2 * scale)}px` }}
                    className="world-place-label"
                  >
                    {place.name} ({place.photo_count})
                  </text>
                </g>
              )
            })}
        </svg>
      </div>

      {!activeCountry ? (
        <div className="world-country-grid" aria-label="国家与地区列表">
          {countries.map((country) => (
            <button
              key={country.key}
              type="button"
              className="world-country-card"
              onClick={() => selectCountry(country.key)}
            >
              <PhotoStack covers={country.covers} size="sm" />
              <div className="world-country-body">
                <strong>{country.displayName}</strong>
                <span>{country.regionCount} 个地区 · {country.placeCount} 个地点</span>
                <small>{country.photoCount.toLocaleString()} 张照片</small>
              </div>
              <span className="world-country-arrow">下钻 →</span>
            </button>
          ))}
        </div>
      ) : (
        <div className="world-country-grid" aria-label={`${activeCountry.displayName} 地点列表`}>
          {filteredCountryPlaces.map((place) => (
            <a key={place.place_id} className="world-country-card" href={`#/places/${place.place_id}`}>
              <PhotoStack covers={place.covers ?? []} size="sm" />
              <div className="world-country-body">
                <strong>{place.name}</strong>
                <span>{[place.regionName, place.city].filter(Boolean).join(' · ') || activeCountry.displayName}</span>
                <small>{place.photo_count.toLocaleString()} 张照片</small>
              </div>
              <span className="world-country-arrow">查看 →</span>
            </a>
          ))}
        </div>
      )}
    </div>
  )
}
