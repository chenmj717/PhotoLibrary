import { useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { useWheelZoom } from '../hooks/useWheelZoom'
import { PhotoStack } from './PhotoStack'
import type { MapCover } from '../types/map'

export interface OrbitItem {
  id: number
  label: string
  meta: string
  covers: MapCover[]
  x: number
  y: number
}

interface MapCalloutOrbitProps {
  items: OrbitItem[]
  map: ReactNode
  onSelect: (id: number) => void
  ariaLabel?: string
  onWheelZoom?: (delta: number) => void
  balanced?: boolean
}

type Side = 'top' | 'right' | 'bottom' | 'left'

function sideFor(item: OrbitItem): Side {
  // Map callouts live on the left/right only. This keeps the map's vertical
  // layout stable when cards are added or removed.
  return item.x < 50 ? 'left' : 'right'
}

interface Line {
  id: number
  x1: number
  y1: number
  x2: number
  y2: number
}

export function MapCalloutOrbit({ items, map, onSelect, ariaLabel, onWheelZoom, balanced = false }: MapCalloutOrbitProps) {
  const wheelRef = useWheelZoom<HTMLDivElement>((delta) => onWheelZoom?.(delta))
  const stageRef = useRef<HTMLDivElement | null>(null)
  const mapRef = useRef<HTMLDivElement | null>(null)
  const cardRefs = useRef(new Map<number, HTMLButtonElement>())
  const [lines, setLines] = useState<Line[]>([])
  const [size, setSize] = useState({ width: 0, height: 0 })

  useLayoutEffect(() => {
    const measure = () => {
      const stage = stageRef.current
      const mapNode = mapRef.current
      if (!stage || !mapNode) return
      const stageRect = stage.getBoundingClientRect()
      const mapRect = mapNode.getBoundingClientRect()
      const next: Line[] = []
      for (const item of items) {
        const card = cardRefs.current.get(item.id)
        if (!card) continue
        const cardRect = card.getBoundingClientRect()
        next.push({
          id: item.id,
          x1: mapRect.left - stageRect.left + (item.x / 100) * mapRect.width,
          y1: mapRect.top - stageRect.top + (item.y / 100) * mapRect.height,
          x2: cardRect.left - stageRect.left + cardRect.width / 2,
          y2: cardRect.top - stageRect.top + cardRect.height / 2,
        })
      }
      setSize({ width: stageRect.width, height: stageRect.height })
      setLines(next)
    }
    measure()
    const observer = new ResizeObserver(measure)
    if (stageRef.current) observer.observe(stageRef.current)
    if (mapRef.current) observer.observe(mapRef.current)
    for (const card of cardRefs.current.values()) observer.observe(card)
    const timer = window.setTimeout(measure, 120)
    return () => {
      observer.disconnect()
      window.clearTimeout(timer)
    }
  }, [items])

  const groups: Record<Side, OrbitItem[]> = { top: [], right: [], bottom: [], left: [] }
  if (balanced) {
    const ordered = [...items].sort((left, right) => left.y - right.y)
    ordered.forEach((item, index) => groups[index % 2 === 0 ? 'left' : 'right'].push(item))
  } else {
    for (const item of items) groups[sideFor(item)].push(item)
  }

  const renderCard = (item: OrbitItem) => (
    <button
      key={item.id}
      type="button"
      className="orbit-card"
      ref={(node) => {
        if (node) cardRefs.current.set(item.id, node)
        else cardRefs.current.delete(item.id)
      }}
      onClick={() => onSelect(item.id)}
      aria-label={item.label + '，' + item.meta}
    >
      <span className="orbit-card-photo">
        <PhotoStack covers={item.covers} size="sm" />
      </span>
      <span className="orbit-card-copy">
        <strong>{item.label}</strong>
        <span>{item.meta}</span>
      </span>
    </button>
  )

  return (
    <div className="orbit-stage" ref={(node) => { stageRef.current = node; wheelRef(node) }} aria-label={ariaLabel}>
      <div className="orbit-middle">
        <div className="orbit-col orbit-col-left">{groups.left.map(renderCard)}</div>
        <div className="orbit-map" ref={mapRef}>{map}</div>
        <div className="orbit-col orbit-col-right">{groups.right.map(renderCard)}</div>
      </div>

      {size.width > 0 && (
        <svg className="orbit-lines" viewBox={'0 0 ' + size.width + ' ' + size.height} preserveAspectRatio="none" aria-hidden="true">
          {lines.map((line) => (
            <g key={line.id}>
              <path d={'M ' + line.x1 + ' ' + line.y1 + ' C ' + line.x1 + ' ' + ((line.y1 + line.y2) / 2) + ' ' + line.x2 + ' ' + ((line.y1 + line.y2) / 2) + ' ' + line.x2 + ' ' + line.y2} className="orbit-line" />
              <circle cx={line.x1} cy={line.y1} r="2.4" className="orbit-dot" />
            </g>
          ))}
        </svg>
      )}
    </div>
  )
}