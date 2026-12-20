import { useState, useRef, useLayoutEffect, useMemo } from 'react'
import {
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  Maximize2,
  Minimize2,
  Minus,
  Plus,
  ScanText,
  X,
} from 'lucide-react'
import { original } from './client'
import { formatDate, locator, revision, type Source } from './design'

type ReaderProps = {
  source: Source
  close: () => void
  wide: boolean
  onToggle?: () => void
}

// A flowing text version keeps search results readable on narrow screens.
// The original is always available separately for visual verification.
export function Reader({ source, close, wide, onToggle }: ReaderProps) {
  const { doc, chunk } = source
  const pages = [...new Set(doc.chunks.map((c) => c.page))].sort((a, b) => a - b)
  const [page, setPage] = useState(chunk.page)
  const [zoom, setZoom] = useState(100)
  const current = pages.indexOf(page)
  const pdf = /\.pdf$/i.test(doc.file) && !doc.id.startsWith('up-')
  const url = useMemo(() => original(doc, page), [doc, page])
  const viewport = useRef<HTMLDivElement>(null)
  const focus = useRef<HTMLElement>(null)

  useLayoutEffect(() => {
    const box = viewport.current!
    box.scrollTop = 0
    const rect = focus.current?.getBoundingClientRect()
    if (rect && rect.bottom > box.getBoundingClientRect().bottom)
      box.scrollTop = rect.top - box.getBoundingClientRect().top - 60
  }, [chunk.id, page])

  return (
    <aside className={'reader' + (wide ? ' expanded' : '')} aria-label="Просмотр документа">
      <div className="reader-title">
        <ScanText size={18} />
        <h2>Текст документа</h2>
        {onToggle && (
          <button
            className="icon"
            onClick={onToggle}
            aria-label={wide ? 'Свернуть просмотр' : 'Развернуть просмотр'}
          >
            {wide ? <Minimize2 /> : <Maximize2 />}
          </button>
        )}
        <button className="icon" onClick={close} aria-label="Закрыть документ">
          <X />
        </button>
      </div>
      <div className="reader-tools">
        <button
          className="icon"
          aria-label="Предыдущая страница"
          disabled={current <= 0}
          onClick={() => setPage(pages[current - 1])}
        >
          <ChevronLeft />
        </button>
        <span>
          {locator(doc, page, true)} из {pages.at(-1)}
        </span>
        <button
          className="icon"
          aria-label="Следующая страница"
          disabled={current === pages.length - 1}
          onClick={() => setPage(pages[current + 1])}
        >
          <ChevronRight />
        </button>
        <span className="tool-space" />
        <button
          className="icon"
          aria-label="Уменьшить"
          disabled={zoom <= 80}
          onClick={() => setZoom(zoom - 10)}
        >
          <Minus />
        </button>
        <button className="zoom" aria-label="Сбросить масштаб" onClick={() => setZoom(100)}>
          {zoom}%
        </button>
        <button
          className="icon"
          aria-label="Увеличить"
          disabled={zoom >= 160}
          onClick={() => setZoom(zoom + 10)}
        >
          <Plus />
        </button>
        <i />
        <a
          className="original"
          href={url}
          download={pdf ? undefined : doc.file}
          rel="noopener noreferrer"
          target={pdf ? '_blank' : undefined}
          title={pdf ? 'Открыть исходный PDF в новой вкладке' : 'Скачать оригинал'}
        >
          {pdf ? <ExternalLink size={15} /> : <Download size={15} />} Оригинал
        </a>
      </div>
      <div className="paper-holder" tabIndex={0} ref={viewport}>
        <article className="paper" style={{ fontSize: zoom + '%' }}>
          <div className="paper-label">
            <span>{doc.code}</span>
            <span>{[revision(doc), formatDate(doc.date)].filter(Boolean).join('   /   ')}</span>
          </div>
          <h3>{doc.title}</h3>
          {doc.chunks
            .filter((c) => c.page === page)
            .map((c, index, list) => {
              const match = c.id === chunk.id
              return (
                <section key={c.id} ref={match ? focus : undefined}>
                  {list[index - 1]?.section !== c.section && <h4>{c.section}</h4>}
                  <p>{match ? <mark>{c.text}</mark> : c.text}</p>
                  {c.table?.length ? (
                    <div className="table-scroll">
                      <table>
                        <thead>
                          <tr>
                            {c.table[0].map((cell, i) => (
                              <th key={i}>{cell}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {c.table.slice(1).map((row, j) => (
                            <tr key={j}>
                              {row.map((cell, i) => (
                                <td key={i}>{cell}</td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : null}
                </section>
              )
            })}
          <footer>
            {doc.status === 'archived' ? 'Архивная редакция' : doc.kind}
            <span>{locator(doc, page, true)}</span>
          </footer>
        </article>
      </div>
      {chunk.page !== page && (
        <button className="back-to-cite" onClick={() => setPage(chunk.page)}>
          <ScanText size={15} />К фрагменту на {locator(doc, chunk.page)}
        </button>
      )}
    </aside>
  )
}
