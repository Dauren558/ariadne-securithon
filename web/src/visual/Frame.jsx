import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Maximize2, Minimize2 } from 'lucide-react'
import '../visual.css'

export const colors = {
  ok: '#64e6c9', info: '#8bbcff', risk: '#ff7887', unknown: '#f6be64'
}

export function Tool({ title, Icon, ...props }) {
  return <button type="button" className="evg-tool" aria-label={title} title={title} {...props}>
    <Icon size={16} strokeWidth={1.7} />
  </button>
}

export function Frame({ title, expanded, toggle, caption, tools, children }) {
  const ref = useRef(null)
  useEffect(() => {
    const dialog = ref.current
    if (!expanded || !dialog) return
    dialog.showModal()
    return () => dialog.close()
  }, [expanded])
  const body = <div className="evg-frame">
    <div className="evg-tools">
      <div className="evg-caption">{caption}</div>
      <div className="evg-actions">{tools}<span className="evg-divider"/>
        <Tool title={expanded ? 'Свернуть граф' : 'Развернуть граф'}
          Icon={expanded ? Minimize2 : Maximize2} onClick={toggle} />
      </div>
    </div>
    {children}
  </div>
  return expanded ? <dialog className="evg-dialog" aria-label={title} ref={ref}
    onCancel={toggle}>{body}</dialog> : body
}

export function useSize() {
  const ref = useRef(null)
  const [size, setSize] = useState({ width: 620, height: 330 })
  useLayoutEffect(() => {
    const element = ref.current
    const update = () => {
      const width = element.clientWidth, height = element.clientHeight
      if (width && height) setSize({width, height})
    }
    update()
    const observer = new ResizeObserver(update)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return [ref, size]
}

export function useDrag(onMove) {
  const start = useRef(null)
  const [dragging, setDragging] = useState(false)
  const stop = () => {
    start.current = null
    setDragging(false)
  }
  return {
    'data-dragging': dragging,
    onPointerDown(e) {
      if (e.button !== 0 || e.target.closest('button') || !e.isPrimary) return
      e.currentTarget.setPointerCapture(e.pointerId)
      start.current = { x: e.clientX, y: e.clientY }
      setDragging(true)
    },
    onPointerMove(e) {
      if (!start.current || !e.isPrimary) return
      onMove(e.clientX - start.current.x, e.clientY - start.current.y)
      start.current = { x: e.clientX, y: e.clientY }
    },
    onPointerUp: stop, onLostPointerCapture: stop, onPointerCancel: stop
  }
}
