import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'
import type { Answer, Chunk, Doc } from './client'

export type Source = { doc: Doc; chunk: Chunk }
export type View = 'Поиск и анализ' | 'Документы' | 'История'

export function formatDate(iso: string) {
  return iso.slice(0, 10).split('-').reverse().join('.')
}

export function locator(doc: Doc, page: number, full = false) {
  const block = doc.id.startsWith('up-') && !/\.pdf$/i.test(doc.file)
  return [block ? (full ? 'Блок' : 'блок') : full ? 'Страница' : 'с.', page].join(' ')
}

export function revision(doc: Doc) {
  return doc.revision && doc.revision !== '—' ? 'ред. ' + doc.revision : ''
}

export function modeLabel(answer: Answer) {
  switch (answer.mode) {
    case 'llm':
      return answer.model ? 'Модель ' + answer.model : 'Локальная модель'
    case 'recorded':
      return 'Запись ответа' + (answer.model ? ' · ' + answer.model : '')
    case 'browser':
      return 'Поиск в браузере'
    case 'extract':
      return 'Извлечение цитат'
  }
}

export function FileType({ doc }: { doc: Doc }) {
  const ext = doc.file.split('.').pop()?.toLowerCase()
  return (
    <span className={'file-icon ' + ext} aria-label={ext}>
      {ext}
    </span>
  )
}

export function Dialog({
  title,
  children,
  close,
}: {
  title: string
  children: ReactNode
  close: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = ref.current!
    el.showModal()
    return () => el.close()
  }, [])
  return (
    <dialog
      ref={ref}
      onCancel={close}
      aria-label={title}
      onClick={(e) => {
        if (e.target === ref.current) close()
      }}
    >
      <div className="modal-body">
        <header>
          <h2>{title}</h2>
          <button className="icon" aria-label="Закрыть" onClick={close}>
            <X />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  )
}

// Contours drawn as one field across the sidebar, with an arbitrary well marker.
export function Strata() {
  return (
    <svg className="strata" aria-hidden="true" viewBox="0 0 240 240" fill="none">
      <defs>
        <linearGradient id="rock" x2="0%" y2="100%">
          <stop stopColor="#55ead4" stopOpacity=".85" />
          <stop stopColor="#42c6df" offset=".3" stopOpacity=".34" />
          <stop stopColor="#227cbb" offset="1" stopOpacity=".06" />
        </linearGradient>
      </defs>
      <g stroke="url(#rock)" strokeWidth=".83">
        {Array.from({ length: 24 }, (_, i) => (
          <path
            key={i}
            d={`M-20 ${71 + i * 5.9} C 10 ${68 + i * 5.2}, 36 ${124 + i * 2.7}, 100 ${88 + i * 4.5} S 187 ${44 + i * 8.4}, 260 ${24 + i * 5.6}`}
          />
        ))}
      </g>
      <path d="M146 30v112" stroke="#43ccc1" strokeDasharray="3 4" strokeWidth=".8" />
      <circle cx="146" cy="65" r="9" fill="#5be3d5" fillOpacity=".1" stroke="#5be3d5" strokeOpacity=".4" />
      <circle cx="146" cy="65" r="3.3" fill="#77f4de" />
    </svg>
  )
}
