import { useRef, useState } from 'react'
import {
  ChevronRight,
  LoaderCircle,
  MessageSquareText,
  Search,
  ThumbsDown,
  ThumbsUp,
  Upload,
} from 'lucide-react'
import { type Answer, type Doc, type State, upload } from './client'
import { FileType, formatDate, modeLabel, revision, type Source, type View } from './design'

type Props = {
  view: View
  state: State
  onAdd: (doc: Doc) => void
  onShow: (answer: Answer) => void
  onOpen: (source: Source) => void
  report: (message: string) => void
  selectedId?: string
}

function match(text: string, query: string) {
  return text.toLocaleLowerCase('ru').includes(query.trim().toLocaleLowerCase('ru'))
}

export function Browse({ view, state, onAdd, onOpen, onShow, selectedId, report }: Props) {
  const [query, setQuery] = useState('')
  const [pending, setPending] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const library = view === 'Документы'
  const docs = state.docs.filter((d) => match([d.title, d.code, d.kind, d.file].join(' '), query))
  const history = state.history.filter((h) => match(h.question, query))
  const size = library ? docs.length : history.length

  async function addFile(file: File) {
    setPending(true)
    try {
      const doc = await upload(file)
      setQuery('')
      onAdd(doc)
    } catch (e) {
      report(e instanceof Error ? e.message : 'Не удалось загрузить документ')
    } finally {
      setPending(false)
    }
  }

  return (
    <section className="browse">
      <header>
        <h1>
          {view} <span>{size}</span>
        </h1>
        {library && state.live && (
          <>
            <input
              hidden
              accept=".pdf,.docx,.txt,.md"
              type="file"
              ref={input}
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (file) addFile(file)
                e.target.value = ''
              }}
            />
            <button className="primary" disabled={pending} onClick={() => input.current?.click()}>
              {pending ? <LoaderCircle className="spin" size={16} /> : <Upload size={16} />} Загрузить
            </button>
          </>
        )}
      </header>
      <p>
        {library
          ? state.live
            ? 'Для загрузки доступны PDF, DOCX, TXT и MD.'
            : 'Учебный фонд участка «Северный». Добавление документов доступно в локальной версии.'
          : state.live
            ? 'Вопросы и оценки хранятся на локальном сервере.'
            : 'Вопросы и оценки сохраняются в этом браузере.'}
      </p>
      <label className="filter">
        <Search size={18} />
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={library ? 'Название, тип или код документа' : 'Найти вопрос'}
        />
      </label>
      {!size && <p>{query ? 'Ничего не найдено. Измените запрос.' : 'Пока здесь пусто.'}</p>}
      {library
        ? docs.map((doc) => (
            <button
              className={'browse-row' + (selectedId === doc.id ? ' selected' : '')}
              key={doc.id}
              onClick={() => onOpen({ doc, chunk: doc.chunks[0] })}
            >
              <FileType doc={doc} />
              <span>
                <b>{doc.title}</b>
                <small>
                  {[doc.code, revision(doc), formatDate(doc.date), doc.status === 'archived' ? 'Архив' : '']
                    .filter(Boolean)
                    .join(' · ')}
                </small>
              </span>
              <ChevronRight size={17} />
            </button>
          ))
        : history.map((answer) => (
            <button className="browse-row" key={answer.id} onClick={() => onShow(answer)}>
              <MessageSquareText size={20} />
              <span>
                <b>{answer.question}</b>
                <small>
                  {new Date(answer.created).toLocaleString('ru-RU', {
                    dateStyle: 'short',
                    timeStyle: 'short',
                  })}{' '}
                  · {modeLabel(answer)}
                </small>
              </span>
              {answer.vote === 1 && <ThumbsUp aria-label="Полезно" size={15} />}
              {answer.vote === -1 && <ThumbsDown aria-label="Не полезно" size={15} />}
              <ChevronRight size={17} />
            </button>
          ))}
    </section>
  )
}
