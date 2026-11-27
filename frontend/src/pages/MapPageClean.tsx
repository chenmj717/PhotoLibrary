import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getMapRegions } from '../api/map'
import { getPlaces } from '../api/places'
import { getLogicalPhotos } from '../api/logicalPhotos'
import { getLocationCoverage, runLocationRecognition } from '../api/location'
import { resolveApiUrl } from '../api/client'
import type { LocationCoverage } from '../types/location'
import type { LogicalPhotoListItem } from '../types/logicalPhoto'
import { AssignPlaceDialog } from '../components/AssignPlaceDialog'
import { PhotoDetailDialog } from '../components/PhotoDetailDialog'
import { PhotoStack } from '../components/PhotoStack'
import { MapCalloutOrbit } from '../components/MapCalloutOrbit'
import type { OrbitItem } from '../components/MapCalloutOrbit'
import { CHINA_PROVINCES } from '../data/chinaProvinces'
import type { ChinaProvinceShape } from '../data/chinaProvinces'
import type { MapCover, MapRegion } from '../types/map'
import type { Place } from '../types/place'
import '../map-v2.css'

const W = 1000
const H = 620
const LON0 = 73
const LON1 = 135
const LAT0 = 18
const LAT1 = 54
const SPECIAL: Record<string, string> = {
  内蒙古自治区: '内蒙古', 广西壮族自治区: '广西', 西藏自治区: '西藏',
  宁夏回族自治区: '宁夏', 新疆维吾尔自治区: '新疆', 香港特别行政区: '香港', 澳门特别行政区: '澳门',
}
function cityPath(feature: { polygons: number[][][] }): string {
  return feature.polygons.map((ring) => ring.map(([lon, lat], index) => {
    const point = project(lon, lat)
    return (index === 0 ? 'M ' : 'L ') + point.x.toFixed(1) + ' ' + point.y.toFixed(1)
  }).join(' ') + ' Z').join(' ')
}
function short(value: string | null | undefined): string {
  if (!value) return ''
  return SPECIAL[value.trim()] ?? value.trim().replace(/(省|市|自治区|特别行政区)$/u, '')
}
function project(lon: number, lat: number) {
  return { x: ((lon - LON0) / (LON1 - LON0)) * W, y: ((LAT1 - lat) / (LAT1 - LAT0)) * H }
}
function shapeFor(region: MapRegion): ChinaProvinceShape | null {
  const name = short(region.region) || short(region.country)
  return CHINA_PROVINCES.find((shape) => short(shape.name) === name) ?? null
}
function regionFor(regions: MapRegion[], name: string): MapRegion | null {
  return regions.find((region) => (short(region.region) || short(region.country)) === short(name)) ?? null
}
function placeText(place: Place): string {
  return [place.country, place.region, place.city, place.district].filter((value): value is string => Boolean(value) && value !== place.name).filter((value, index, list) => list.indexOf(value) === index).join(' · ')
}
function logicalThumb(item: LogicalPhotoListItem): string | null {
  const path = item.representative.thumbnail_url
  if (!path) return null
  try { return resolveApiUrl(path) } catch { return null }
}
function mosaicOf(regions: MapRegion[], memories: Record<number, { custom_image_url?: string; cover_logical_photo_id?: number }>): string[] {
  const urls: string[] = []
  const seen = new Set<string>()
  for (const region of regions) for (const place of region.places) {
    const memory = memories[place.place_id]
    const cover = place.covers.find((item) => item.logical_photo_id === memory?.cover_logical_photo_id) ?? place.covers[0]
    if (cover && !seen.has(cover.thumbnail_url)) {
      try {
        const url = resolveApiUrl(cover.thumbnail_url)
        seen.add(cover.thumbnail_url)
        urls.push(url)
      } catch {}
    }
    if (urls.length >= 24) break
  }
  return urls
}

interface DragState { startX: number; startY: number; panX: number; panY: number }

function CountryMap({ items, labels, placeMarkers, mosaic, view, balanced, onSelect, onPan, onZoom }: {
  items: OrbitItem[]
  labels: OrbitItem[]
  placeMarkers: Array<{ id: number; name: string; adcode: number; photoCount: number; x: number; y: number }>
  mosaic: string[]
  view: { x: number; y: number; width: number; height: number }
  balanced: boolean
  onSelect: (adcode: number) => void
  onPan: (x: number, y: number) => void
  onZoom: (delta: number) => void
}) {
  const surfaceRef = useRef<HTMLDivElement | null>(null)
  const dragRef = useRef<DragState | null>(null)
  const dragMovedRef = useRef(false)
  const [dragging, setDragging] = useState(false)
  const startDrag = (event: React.PointerEvent<HTMLDivElement>) => {
    const rect = surfaceRef.current?.getBoundingClientRect()
    if (!rect) return
    dragRef.current = { startX: event.clientX, startY: event.clientY, panX: view.x, panY: view.y }
    dragMovedRef.current = false
    setDragging(true)
  }
  const moveDrag = (event: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    const rect = surfaceRef.current?.getBoundingClientRect()
    if (!drag || !rect) return
    const dx = ((event.clientX - drag.startX) / rect.width) * view.width
    const dy = ((event.clientY - drag.startY) / rect.height) * view.height
    const moved = Math.abs(event.clientX - drag.startX) > 3 || Math.abs(event.clientY - drag.startY) > 3
    if (moved) {
      dragMovedRef.current = true
      if (!event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.setPointerCapture(event.pointerId)
    }
    onPan(drag.panX - dx, drag.panY - dy)
  }
  const endDrag = () => { dragRef.current = null; setDragging(false) }
  const labelRows = useMemo(() => {
    let lastLeft = -Infinity
    let lastRight = -Infinity
    return [...labels]
      .sort((left, right) => left.y - right.y)
      .map((item) => {
        const side = item.x >= 50 ? 'right' : 'left'
        const pinX = view.x + (item.x / 100) * view.width
        const pinY = view.y + (item.y / 100) * view.height
        const previous = side === 'right' ? lastRight : lastLeft
        const y = Math.max(pinY + 4, previous + 17)
        if (side === 'right') lastRight = y
        else lastLeft = y
        return { item, side, pinX, pinY, x: pinX + (side === 'right' ? 10 : -10), y }
      })
  }, [labels, view])
  return (
    <div
      ref={surfaceRef}
      className={'map-pan-surface' + (dragging ? ' map-pan-surface-dragging' : '')}
      onPointerDown={startDrag}
      onPointerMove={moveDrag}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onWheel={(event) => { event.preventDefault(); onZoom(event.deltaY > 0 ? 0.5 : -0.5) }}
    >
      <MapCalloutOrbit
        items={items}
        balanced={balanced}
        onSelect={(id) => onSelect(id)}
        onWheelZoom={onZoom}
        map={(
          <div className="map-canvas china-map-canvas">
            <div className="map-mosaic">{mosaic.map((url) => <img key={url} src={url} alt="" />)}</div>
            <svg className="china-map" viewBox={view.x + ' ' + view.y + ' ' + view.width + ' ' + view.height} preserveAspectRatio="xMidYMid meet">
              <rect x={view.x} y={view.y} width={view.width} height={view.height} className="map-ocean" />
              {CHINA_PROVINCES.map((shape) => {
                const entry = labels.find((item) => item.label === short(shape.name))
                const count = entry ? Number(entry.meta.split(' ')[0]) || 0 : 0
                const heat = count >= 700 ? ' province-heat-3' : count >= 300 ? ' province-heat-2' : count > 0 ? ' province-heat-1' : ''
                return <path key={shape.adcode} d={shape.path} className={'province-shape' + heat} onClick={(event) => { event.stopPropagation(); if (!dragMovedRef.current) onSelect(shape.adcode) }} />
              })}
              {placeMarkers.map((place) => {
                const px = view.x + (place.x / 100) * view.width
                const py = view.y + (place.y / 100) * view.height
                return (
                  <g key={'place-' + place.id} className="country-place-marker" onClick={(event) => { event.stopPropagation(); if (!dragMovedRef.current) onSelect(place.adcode) }} style={{ cursor: 'pointer' }}>
                    <title>{place.name} · {place.photoCount} 张照片 · 点击进入省份地图</title>
                    <circle cx={px} cy={py} r={view.width < 700 ? 4 : 3} />
                    {view.width < 700 && <text x={px + 6} y={py - 5}>{place.name}</text>}
                  </g>
                )
              })}
              {labelRows.map(({ item, side, pinX, pinY, x, y }) => (
                <g key={'label-' + item.id} onClick={(event) => { event.stopPropagation(); if (!dragMovedRef.current) onSelect(item.id) }} style={{ cursor: 'pointer' }}>
                  <circle cx={pinX} cy={pinY} r={Math.min(16, 4 + Math.sqrt(Number(item.meta.split(' ')[0]) || 1) * 0.45)} className="footprint-halo" />
                  <circle cx={pinX} cy={pinY} r="3.5" className="tr-leader-origin" />
                  {Math.abs(y - pinY) > 8 && <line x1={pinX} y1={pinY} x2={x} y2={y - 3} className="map-label-leader" />}
                  <text x={x} y={y} className="map-region-name" textAnchor={side === 'right' ? 'start' : 'end'}>{item.label} · {item.meta.split(' ')[0]}</text>
                </g>
              ))}
            </svg>
          </div>
        )}
      />
    </div>
  )
}

export function MapPage({ active, provinceAdcode }: { active: boolean; provinceAdcode: number | null }) {
  const [regions, setRegions] = useState<MapRegion[]>([])
  const [places, setPlaces] = useState<Place[]>([])
  const [memories, setMemories] = useState<Record<number, { custom_image_url?: string; cover_logical_photo_id?: number }>>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [mode, setMode] = useState<'split' | 'full'>(() => (localStorage.getItem('photolibrary.map-mode') === 'full' ? 'full' : 'split'))
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const [provinceZoom, setProvinceZoom] = useState(1)
  const [provinceCity, setProvinceCity] = useState<string | null>(null)
  const [detailId, setDetailId] = useState<number | null>(null)
  const [assignIds, setAssignIds] = useState<number[] | null>(null)
  const [coverage, setCoverage] = useState<LocationCoverage | null>(null)
  const [unlocated, setUnlocated] = useState<LogicalPhotoListItem[]>([])
  const [unlocatedTotal, setUnlocatedTotal] = useState(0)
  const [selectedPhotoIds, setSelectedPhotoIds] = useState<number[]>([])
  const [recognitionBusy, setRecognitionBusy] = useState(false)
  const [recognitionMessage, setRecognitionMessage] = useState<string | null>(null)
  const [recognitionError, setRecognitionError] = useState<string | null>(null)
  const [cityFeatures, setCityFeatures] = useState<Array<{ name: string; polygons: number[][][] }>>([])
  const selectionRef = useRef<{ startX: number; startY: number; x: number; y: number } | null>(null)
  const selectedShape = provinceAdcode !== null ? CHINA_PROVINCES.find((shape) => shape.adcode === provinceAdcode) ?? null : null

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const payload = await getMapRegions()
      setRegions(payload.regions)
      setPlaces((await getPlaces({ pageSize: 200 })).items)
      const [coveragePayload, unlocatedPayload] = await Promise.all([
        getLocationCoverage(),
        getLogicalPhotos({ location: 'missing', page: 1, pageSize: 12 }),
      ])
      setCoverage(coveragePayload)
      setUnlocated(unlocatedPayload.items)
      setUnlocatedTotal(unlocatedPayload.total)
    } catch (caught: unknown) { setError(caught instanceof Error ? caught.message : '加载地图失败') } finally { setLoading(false) }
  }, [])
  useEffect(() => { void load() }, [load])
  useEffect(() => { setProvinceCity(null); setProvinceZoom(1) }, [provinceAdcode])
  useEffect(() => {
    if (!selectedShape) { setCityFeatures([]); return }
    let cancelled = false
    fetch('/map-data/provinces/' + selectedShape.adcode + '.json')
      .then((response) => (response.ok ? response.json() : null))
      .then((payload) => { if (!cancelled && payload && Array.isArray(payload.features)) setCityFeatures(payload.features) })
      .catch(() => {})
    return () => { cancelled = true }
  }, [selectedShape])

  const china = regions.filter((region) => (region.country ?? '中国') === '中国')
  const all = china.filter((region) => region.latitude !== null && region.longitude !== null && shapeFor(region))
  const view = useMemo(() => {
    const width = W / zoom
    const height = H / zoom
    const maxX = Math.max(0, W - width)
    const maxY = Math.max(0, H - height)
    return {
      x: Math.min(maxX, Math.max(0, pan.x)),
      y: Math.min(maxY, Math.max(0, pan.y)),
      width,
      height,
    }
  }, [zoom, pan])
  const pointPercent = (region: MapRegion) => {
    const point = project(region.longitude as number, region.latitude as number)
    return { x: ((point.x - view.x) / view.width) * 100, y: ((point.y - view.y) / view.height) * 100 }
  }
  const items: OrbitItem[] = all.map((region) => {
    const point = pointPercent(region)
    return { id: shapeFor(region)?.adcode ?? 0, label: short(region.region) || region.key, meta: region.photo_count + ' 张照片 · ' + region.place_count + ' 个地点', covers: region.covers, x: point.x, y: point.y }
  })
  const visible = mode === 'full' ? items : [...items].sort((left, right) => right.meta.localeCompare(left.meta)).slice(0, 5)
  const placeMarkers = all.flatMap((region) => {
    const adcode = shapeFor(region)?.adcode
    if (!adcode) return []
    return region.places.flatMap((place) => {
      if (place.latitude === null || place.longitude === null) return []
      const point = project(place.longitude, place.latitude)
      return [{
        id: place.place_id,
        name: place.name,
        adcode,
        photoCount: place.photo_count,
        x: ((point.x - view.x) / view.width) * 100,
        y: ((point.y - view.y) / view.height) * 100,
      }]
    })
  })
  const mosaic = mosaicOf(all, memories)

  if (selectedShape) {
    const region = regionFor(china, selectedShape.name)
    const provinceAllPlaces = places.filter((place) => place.region === selectedShape.name || place.region === short(selectedShape.name)).filter((place) => place.latitude !== null && place.longitude !== null)
    const cityMap = new Map<string, number>()
    for (const place of provinceAllPlaces) {
      const city = place.city || '未标注城市'
      cityMap.set(city, (cityMap.get(city) ?? 0) + place.photo_count)
    }
    const cityStats = Array.from(cityMap.entries()).sort((left, right) => right[1] - left[1])
    const provincePlaces = provinceCity ? provinceAllPlaces.filter((place) => (place.city || '未标注城市') === provinceCity) : provinceAllPlaces
    const provincePhotoCount = provincePlaces.reduce((sum, place) => sum + place.photo_count, 0)
    const bbox = selectedShape.bbox
    const provinceView = [bbox[0] + (bbox[2] - bbox[0]) * (1 - 1 / provinceZoom) / 2, bbox[1] + (bbox[3] - bbox[1]) * (1 - 1 / provinceZoom) / 2, (bbox[2] - bbox[0]) / provinceZoom, (bbox[3] - bbox[1]) / provinceZoom].join(' ')
    const provinceItems: OrbitItem[] = provincePlaces.map((place) => {
      const point = project(place.longitude as number, place.latitude as number)
      return { id: place.id, label: place.name, meta: place.photo_count + ' 张照片', covers: place.covers ?? [], x: ((point.x - selectedShape.bbox[0]) / (selectedShape.bbox[2] - selectedShape.bbox[0])) * 100, y: ((point.y - selectedShape.bbox[1]) / (selectedShape.bbox[3] - selectedShape.bbox[1])) * 100 }
    })
    return (
      <main className={'main-content map-page' + (mode === 'full' ? ' map-page-full' : '')}>
        <button type="button" className="map-province-back" onClick={() => { window.location.hash = '#/map' }}>← 返回中国地图</button>
        {mode === 'full' && (
          <div className="map-fixed-switch"><button type="button" onClick={() => setMode('split')}>信息 + 地图</button><button type="button" className="map-view-active" onClick={() => setMode('full')}>全屏地图</button></div>
        )}
        <div className="library-heading"><div><h1>{selectedShape.name}</h1><p className="page-subtitle">{region ? region.photo_count + ' 张照片 · ' + region.place_count + ' 个地点' : '暂无照片'}</p></div><div className="map-view-switch"><button type="button" onClick={() => { window.location.hash = '#/map' }}>← 中国地图</button><button type="button" className={mode === 'full' ? 'map-view-active' : ''} onClick={() => setMode(mode === 'full' ? 'split' : 'full')}>{mode === 'full' ? '退出全屏' : '全屏地图'}</button></div></div>
        <div className="province-footprint-head">
          <div className="province-footprint-copy">
            <span className="footprint-kicker">PROVINCE FOOTPRINT · 省内足迹</span>
            <strong>{cityStats.length} 个城市 · {provinceAllPlaces.length} 个地点</strong>
            <p>{provincePhotoCount.toLocaleString()} 张照片 · 已选择 {provinceCity || '全部城市'}</p>
          </div>
          <div className="province-city-chips" role="group" aria-label="按城市筛选">
            <button type="button" className={provinceCity === null ? 'city-chip city-chip-active' : 'city-chip'} onClick={() => setProvinceCity(null)}>全部</button>
            {cityStats.map(([city, count]) => <button key={city} type="button" className={provinceCity === city ? 'city-chip city-chip-active' : 'city-chip'} onClick={() => setProvinceCity(provinceCity === city ? null : city)}>{city}<span>{count}</span></button>)}
          </div>
        </div>
        <div className="map-zoom-controls province-zoom-controls" role="group" aria-label="省份地图缩放">
          <button type="button" onClick={() => setProvinceZoom((value) => Math.max(1, value - 0.5))}>−</button>
          <span className="map-zoom-label">{provinceZoom.toFixed(1)}×</span>
          <button type="button" onClick={() => setProvinceZoom((value) => Math.min(4, value + 0.5))}>＋</button>
          <button type="button" className="map-zoom-reset" onClick={() => setProvinceZoom(1)}>重置</button>
        </div>
        <div className="province-map-card" onWheel={(event) => { event.preventDefault(); setProvinceZoom((value) => Math.max(1, Math.min(4, value + (event.deltaY > 0 ? -0.5 : 0.5)))) }}>
        <MapCalloutOrbit items={provinceItems} balanced onSelect={(placeId) => { window.location.hash = '#/places/' + placeId }} onWheelZoom={(delta) => setProvinceZoom((value) => Math.max(1, Math.min(4, value + delta * 0.5)))} map={<div className="map-canvas"><div className="map-mosaic">{mosaicOf(all, memories).map((url) => <img key={url} src={url} alt="" />)}</div><svg className="province-map" viewBox={provinceView} preserveAspectRatio="xMidYMid meet">{CHINA_PROVINCES.map((shape) => <path key={shape.adcode} d={shape.path} className={shape.adcode === selectedShape.adcode ? 'province-shape province-shape-focus' : 'province-shape province-shape-neighbor'} />)}{cityFeatures.map((feature, index) => <path key={'city-' + index} d={cityPath(feature)} className="city-shape" />)}
              {cityStats.map(([city, count]) => {
                const cityPlaces = provincePlaces.filter((place) => (place.city || '未标注城市') === city)
                if (cityPlaces.length === 0) return null
                const points = cityPlaces.map((place) => project(place.longitude as number, place.latitude as number))
                const center = points.reduce((acc, point) => ({ x: acc.x + point.x / points.length, y: acc.y + point.y / points.length }), { x: 0, y: 0 })
                const unit = Math.max(0.6, (selectedShape.bbox[2] - selectedShape.bbox[0]) / 100)
                return (
                  <g key={'city-label-' + city} className="province-city-marker" pointerEvents="none">
                    <circle cx={center.x} cy={center.y} r={unit * 0.5} style={{ strokeWidth: unit * 0.18 }} />
                    <text x={center.x + unit * 1.2} y={center.y - unit * 0.9} style={{ fontSize: unit * 1.5 + 'px', strokeWidth: unit * 0.24 + 'px' }}>{city} · {count}</text>
                  </g>
                )
              })}
            </svg></div>} />
        </div>
        <div className="province-city-grid" aria-label="省内城市足迹">
          {cityStats.map(([city, count]) => (
            <button key={'city-card-' + city} type="button" className={'province-city-card' + (provinceCity === city ? ' province-city-card-active' : '')} onClick={() => setProvinceCity(provinceCity === city ? null : city)}>
              <span>{city}</span>
              <strong>{count.toLocaleString()}</strong>
              <small>张照片</small>
              <i style={{ width: Math.max(6, (count / Math.max(1, cityStats[0][1])) * 100) + '%' }} />
            </button>
          ))}
        </div>
        {detailId !== null && <PhotoDetailDialog logicalPhotoId={detailId} onClose={() => setDetailId(null)} />}
      </main>
    )
  }

  return (
    <main className={'main-content map-page' + (mode === 'full' ? ' map-page-full' : '')}>
      {mode === 'full' && <div className="map-fixed-switch"><button type="button" onClick={() => setMode('split')}>信息 + 地图</button><button type="button" className="map-view-active" onClick={() => setMode('full')}>全屏地图</button></div>}
      <div className="library-heading"><div><h1>地图</h1><p className="page-subtitle">按住地图拖动 · 滚轮或按钮缩放 · 点击省份查看</p></div><div className="map-view-switch"><button type="button" className={mode === 'split' ? 'map-view-active' : ''} onClick={() => setMode('split')}>信息 + 地图</button><button type="button" className={mode === 'full' ? 'map-view-active' : ''} onClick={() => setMode('full')}>全屏地图</button></div></div>
      {loading && <p className="loading-state">正在加载地图…</p>}
      {error && <p className="inline-error">{error}</p>}
      {!loading && !error && (
        <div className="footprint-summary" aria-label="足迹总览">
          <span className="footprint-kicker">MY FOOTPRINT · 我的足迹</span>
          <strong>已点亮 {all.length} 个省份</strong>
          <div className="footprint-progress"><span style={{ width: Math.max(3, (all.length / CHINA_PROVINCES.length) * 100) + '%' }} /></div>
          <p>{all.reduce((sum, region) => sum + region.photo_count, 0).toLocaleString()} 张照片 · {places.length} 个地点 · {all.length}/{CHINA_PROVINCES.length} 省份</p>
        </div>
      )}
      {!loading && !error && (
        <CountryMap
          items={visible}
          labels={items}
          placeMarkers={placeMarkers}
          mosaic={mosaic}
          view={view}
          balanced={mode === 'full'}
          onSelect={(adcode) => { window.location.hash = '#/map/' + adcode }}
          onPan={(x, y) => setPan({ x, y })}
          onZoom={(delta) => setZoom((value) => Math.min(3, Math.max(1, value + delta * 0.5)))}
        />
      )}
      {!loading && !error && (
        <div className="map-zoom-controls map-zoom-floating" role="group" aria-label="地图缩放">
          <button type="button" onClick={() => setZoom((value) => Math.max(1, value - 0.5))}>−</button>
          <span className="map-zoom-label">{zoom.toFixed(1)}×</span>
          <button type="button" onClick={() => setZoom((value) => Math.min(3, value + 0.5))}>＋</button>
          <button type="button" className="map-zoom-reset" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }) }}>重置</button>
        </div>
      )}
      {!loading && !error && (
        <>
          <section className="coverage-panel">
            <div className="coverage-stats">
              <div><strong>{(coverage?.logical_photos ?? all.reduce((sum, region) => sum + region.photo_count, 0)).toLocaleString()}</strong><span>照片</span></div>
              <div><strong>{coverage?.located_logical_photos ?? all.reduce((sum, region) => sum + region.photo_count, 0)}</strong><span>已识别地点</span></div>
              <div className="coverage-warning"><strong>{coverage?.without_location ?? unlocatedTotal}</strong><span>未识别</span></div>
            </div>
            <div className="coverage-actions">
              <button type="button" className="button-primary" disabled={recognitionBusy} onClick={async () => {
                setRecognitionBusy(true)
                setRecognitionError(null)
                try {
                  const result = await runLocationRecognition(50)
                  setRecognitionMessage('自动识别完成：' + result.geocoded + ' 张，建议 ' + result.suggested + ' 条，仍有 ' + result.remaining_without_location + ' 张未识别。')
                  await load()
                } catch (caught: unknown) {
                  setRecognitionError(caught instanceof Error ? caught.message : '自动识别失败')
                } finally { setRecognitionBusy(false) }
              }}>{recognitionBusy ? '正在识别…' : '自动识别地点'}</button>
            </div>
            {recognitionMessage && <p className="batch-message">{recognitionMessage}</p>}
            {recognitionError && <p className="inline-error">{recognitionError}</p>}
          </section>

          <section className="unlocated-panel">
            <div className="unlocated-head">
              <h2>未识别地点的照片 <span className="unlocated-count">{unlocatedTotal}</span></h2>
              <div className="unlocated-actions">
                <button type="button" className="button-secondary" onClick={() => setSelectedPhotoIds(unlocated.map((item) => item.id))}>全选本页</button>
                {selectedPhotoIds.length > 0 && <button type="button" className="button-primary" onClick={() => setAssignIds(selectedPhotoIds)}>分配地点（{selectedPhotoIds.length}）</button>}
              </div>
            </div>
            {unlocated.length === 0 ? <p className="empty-state">全部照片都已分配地点。</p> : (
              <div className="unlocated-list">
                {unlocated.map((item) => {
                  const url = logicalThumb(item)
                  return (
                    <div key={item.id} className="unlocated-row">
                      <label className="unlocated-check"><input type="checkbox" checked={selectedPhotoIds.includes(item.id)} onChange={() => setSelectedPhotoIds((ids) => ids.includes(item.id) ? ids.filter((id) => id !== item.id) : [...ids, item.id])} /></label>
                      {url ? <img className="unlocated-thumb" src={url} alt="" loading="lazy" /> : <span className="unlocated-thumb" />}
                      <span className="unlocated-name">{item.representative.file_name}</span>
                      <span className="unlocated-date">{item.representative.capture_time ? item.representative.capture_time.slice(0, 10) : '日期未知'}</span>
                      <button type="button" className="button-secondary" onClick={() => setDetailId(item.id)}>查看/修改</button>
                      <button type="button" className="button-secondary" onClick={() => setAssignIds([item.id])}>分配地点</button>
                    </div>
                  )
                })}
              </div>
            )}
          </section>

          <div className="map-columns">
            <section className="map-list-card"><h2>有照片的省份</h2><ul className="map-aggregate-list">{all.map((region) => { const adcode = shapeFor(region)?.adcode; return <li key={region.key}><button type="button" className="map-region-link" onClick={() => { if (adcode) window.location.hash = '#/map/' + adcode }}>{[region.country, region.region].filter(Boolean).join(' · ')} →</button><span className="map-count">{region.photo_count} 张照片 · {region.place_count} 个地点</span></li> })}</ul></section>
            <section className="map-list-card map-places-card"><h2>地点</h2><div className="map-place-rows">{places.map((place) => <a key={place.id} className="map-place-row" href={'#/places/' + place.id}><PhotoStack covers={place.covers ?? []} size="sm" /><span className="map-place-row-body"><strong>{place.name}</strong><span>{placeText(place) || '暂无地区信息'}</span></span><span className="map-count">{place.photo_count} 张照片</span></a>)}</div></section>
          </div>
        </>
      )}
      {detailId !== null && <PhotoDetailDialog logicalPhotoId={detailId} onClose={() => setDetailId(null)} />}
      {assignIds !== null && <AssignPlaceDialog logicalPhotoIds={assignIds} selectedPhotos={unlocated.filter((item) => assignIds.includes(item.id)).map((item) => ({ id: item.id, capture_time: item.representative.capture_time }))} onClose={() => setAssignIds(null)} onApplied={(message) => { setAssignIds(null); setSelectedPhotoIds([]); setRecognitionMessage(message); void load() }} />}
    </main>
  )
}