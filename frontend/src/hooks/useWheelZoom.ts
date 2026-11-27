import { useCallback, useEffect, useRef, useState } from 'react'

/**
 * Attach a non-passive wheel listener to an element that may mount later
 * (map canvases render conditionally). Returns a callback ref for JSX.
 */
export function useWheelZoom<T extends HTMLElement>(
  onDelta: (delta: number) => void,
): (node: T | null) => void {
  const [element, setElement] = useState<T | null>(null)
  const callback = useRef(onDelta)
  callback.current = onDelta

  const ref = useCallback((node: T | null) => {
    setElement(node)
  }, [])

  useEffect(() => {
    if (!element) return
    const handler = (event: WheelEvent) => {
      event.preventDefault()
      event.stopPropagation()
      if (event.deltaY === 0) return
      callback.current(event.deltaY < 0 ? 1 : -1)
    }
    element.addEventListener('wheel', handler, { passive: false })
    return () => element.removeEventListener('wheel', handler)
  }, [element])

  return ref
}
