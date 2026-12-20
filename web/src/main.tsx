import { useState, useRef, useEffect, useLayoutEffect, useMemo } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowUp,
  ArrowUpRight,
  ChevronRight,
  CircleHelp,
  Database,
  Files,
  History,
  LoaderCircle,
  Menu,
  MessageSquare,
  MessagesSquare,
  PanelLeft,
  Plus,
  ScanSearch,
  X,
} from 'lucide-react'
import { init, ask, feedback, type Answer, type State } from './client'
import { Dialog, Strata, type View, type Source } from './design'
import { Analysis } from './Analysis'
import { Browse } from './Browse'
import { Reader } from './Reader'
import mark from './horizon.svg?inline'
import './fonts.css'
import './layout.css'
import './results.css'
import './reader.css'

const sections = [
  { icon: ScanSearch, title: 'Поиск и анализ' },
  { icon: Files, title: 'Документы' },
  { icon: History, title: 'История' },
] as const
const sampleNames: Record<number, string> = {
  0: 'Редакции',
  1: 'Замер и предел',
  2: 'Дебит',
  3: 'Стоимость ремонта',
  25: 'Пласт СВ-3',
}

function useMobile() {
  const [compact, set] = useState(() => window.matchMedia('(max-width: 899px)').matches)
  useEffect(() => {
    const media = window.matchMedia('(max-width: 899px)')
    const listener = () => set(media.matches)
    media.addEventListener('change', listener)
    return () => media.removeEventListener('change', listener)
  }, [])
  return compact
}

function About({ state, close }: { state: State; close: () => void }) {
  return (
    <Dialog title="О Горизонте" close={close}>
      <p>
        Учебный поиск по техническим документам. Скважины и параметры участка «Северный» вымышлены. Примеры не
        предназначены для производственных решений.
      </p>
      <h3>{state.live ? 'Локальный режим' : 'Демонстрационный режим'}</h3>
      {state.live ? (
        <p>
          Запросы обрабатывает локальный сервер. Если генерация недоступна или ответ не прошёл проверку,
          система использует извлечение цитат.
        </p>
      ) : (
        <p>
          Поиск работает в браузере. Сохранённые ответы модели, если они есть, помечены отдельно. Генерация в
          реальном времени и загрузка документов доступны только на локальном сервере.
        </p>
      )}
      <h3>Как проверить ответ</h3>
      <p>
        Нажмите на номер цитаты или название источника. В тексте подсвечен найденный фрагмент. Откройте
        оригинал, чтобы сверить форматирование, таблицы и подписи.
      </p>
      <p>
        Кнопка «Выдача» показывает фрагменты после ранжирования. Документы с противоречиями стоит сверить
        вручную.
      </p>
      <button className="primary" onClick={close}>
        Понятно
      </button>
    </Dialog>
  )
}

function Workspace({ initial }: { initial: State }) {
  const [state, setState] = useState(initial)
  const sourceMap = useMemo(() => {
    const entries = new Map<string, Source>()
    state.docs.forEach((doc) => doc.chunks.forEach((chunk) => entries.set(chunk.id, { doc, chunk })))
    return entries
  }, [state.docs])
  const compact = useMobile()
  const [view, setView] = useState<View>('Поиск и анализ')
  const [active, setActive] = useState<Answer | null>(initial.initial)
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState('')
  const [notice, setNotice] = useState('')
  const [about, setAbout] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [drawer, setDrawer] = useState(false)
  const [collapsed, setCollapsed] = useState(false)
  const [source, setSource] = useState<Source | undefined>(() =>
    compact ? undefined : sourceMap.get(initial.initial.selected[0]),
  )
  const input = useRef<HTMLTextAreaElement>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const opener = useRef<HTMLElement | null>(null)
  const reading = !!source && (expanded || compact)
  const menu = compact && drawer
  const search = view === 'Поиск и анализ'

  useEffect(() => {
    if (!notice) return
    const timer = setTimeout(() => setNotice(''), 5000)
    return () => clearTimeout(timer)
  }, [notice])

  useEffect(() => {
    if (compact) {
      setSource(undefined)
      setExpanded(false)
    }
    setDrawer(false)
  }, [compact])

  useLayoutEffect(() => {
    if (!menu && !reading) return
    opener.current = document.activeElement as HTMLElement
    const target = document.querySelector<HTMLElement>(menu ? '.new' : '.reader-title button:last-child')
    target?.focus()
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !document.querySelector('dialog[open]')) {
        if (menu) setDrawer(false)
        else if (compact) setSource(undefined)
        else setExpanded(false)
      }
    }
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('keydown', escape)
      opener.current?.focus({ preventScroll: true })
    }
  }, [menu, reading, compact])

  useLayoutEffect(() => {
    if (!search || !input.current) return
    input.current.style.height = 'auto'
    input.current.style.height = input.current.scrollHeight + 'px'
  }, [query, search])

  useLayoutEffect(() => {
    scroller.current?.scrollTo(0, 0)
  }, [view, active?.id, loading])

  function navigate(next: View) {
    setView(next)
    setDrawer(false)
    setExpanded(false)
    setSource(next === 'Поиск и анализ' && active && !compact ? sourceMap.get(active.selected[0]) : undefined)
  }

  function start() {
    navigate('Поиск и анализ')
    setSource(undefined)
    setActive(null)
    setQuery('')
    requestAnimationFrame(() => input.current?.focus())
  }

  function show(answer: Answer) {
    setView('Поиск и анализ')
    setDrawer(false)
    setExpanded(false)
    setActive(answer)
    setSource(compact ? undefined : sourceMap.get(answer.selected[0]))
  }

  async function submit(question: string) {
    const q = question.trim()
    if (!q || loading) return
    setLoading(q)
    setNotice('')
    setQuery('')
    try {
      const next = await ask(q)
      setState((old) => ({ ...old, history: [next, ...old.history.filter((a) => a.id !== next.id)] }))
      show(next)
    } catch (error) {
      setQuery(q)
      setNotice(error instanceof Error ? error.message : 'Не удалось получить ответ. Повторите запрос.')
    } finally {
      setLoading('')
    }
  }

  async function rate(value: Answer['vote']) {
    if (!active) return
    try {
      await feedback(active.id, value)
      const updated = { ...active, vote: value }
      setState((old) => ({ ...old, history: old.history.map((a) => (a.id === updated.id ? updated : a)) }))
      setActive((previous) => (previous?.id === updated.id ? updated : previous))
    } catch {
      setNotice('Не удалось сохранить оценку. Повторите попытку.')
    }
  }

  const sideVisible = compact ? menu : !collapsed
  const recent = state.history
    .filter((a, i, list) => list.findIndex((b) => b.question === a.question) === i)
    .slice(0, 4)

  return (
    <div className={'app' + (reading ? ' reading' : '')}>
      {menu && <button className="scrim" aria-label="Закрыть меню" onClick={() => setDrawer(false)} />}
      {sideVisible && (
        <aside className="nav" inert={reading || !!loading}>
          <div className="brand">
            <img src={mark} alt="" />
            Горизонт
            {compact && (
              <button className="icon" aria-label="Скрыть меню" onClick={() => setDrawer(false)}>
                <X />
              </button>
            )}
          </div>
          <button className="new" onClick={start}>
            <Plus size={19} />
            Новый вопрос
          </button>
          <nav>
            {sections.map(({ icon: Icon, title }) => (
              <button
                key={title}
                onClick={() => navigate(title)}
                aria-current={view === title ? 'page' : undefined}
              >
                <Icon size={18} />
                {title}
                {title === 'Документы' && <span>{state.docs.length}</span>}
              </button>
            ))}
          </nav>
          <div className="recent">
            <h3>Недавние вопросы</h3>
            {recent.map((a) => (
              <button
                key={a.id}
                onClick={() => show(a)}
                title={a.question}
                className={search && a.id === active?.id ? 'viewing' : ''}
              >
                <MessageSquare size={15} />
                <span>{a.question}</span>
              </button>
            ))}
          </div>
          <div className="terrain">
            <Strata />
          </div>
          <button className="help" onClick={() => setAbout(true)}>
            <CircleHelp size={18} />О проекте
          </button>
        </aside>
      )}
      <div className="workspace">
        <header className="top" inert={reading || menu}>
          <button
            className="icon"
            disabled={!!loading}
            onClick={() => (compact ? setDrawer(true) : setCollapsed(!collapsed))}
            aria-label={compact ? 'Открыть меню' : collapsed ? 'Показать меню' : 'Свернуть меню'}
          >
            {compact ? <Menu /> : <PanelLeft />}
          </button>
          <i />
          <span className="site">
            <Database size={16} />
            Участок «Северный»
          </span>
          <ChevronRight size={14} className="breadcrumb" />
          {search && compact ? (
            <div className="brand-small">
              <img src={mark} alt="" />
              Горизонт
            </div>
          ) : (
            <b>{view}</b>
          )}
          <button className="mode" title="Подробнее о режиме" onClick={() => setAbout(true)}>
            <span />
            {state.live ? 'Локальный режим' : 'Демо-режим'}
          </button>
        </header>
        <div className="stage">
          <main inert={menu || reading}>
            <div className="scroller" ref={scroller} aria-live="polite">
              {search ? (
                loading ? (
                  <section className="analysis">
                    <h1>{loading}</h1>
                    <div className="working">
                      <LoaderCircle className="spin" />
                      Сверяю документы…
                    </div>
                  </section>
                ) : active ? (
                  <Analysis
                    key={active.id}
                    answer={active}
                    sourceMap={sourceMap}
                    selectedId={source?.chunk.id}
                    onOpen={setSource}
                    onVote={rate}
                    report={setNotice}
                    examples={state.examples}
                    onAsk={submit}
                  />
                ) : (
                  <section className="start">
                    <img src={mark} alt="" />
                    <h1>Что нужно проверить?</h1>
                    <p>Задайте свой вопрос или выберите пример из фонда.</p>
                    {[0, 1, 2, 3, 25, 5, 18, 23, 8, 11, 20]
                      .map((i) => state.examples[i])
                      .filter(Boolean)
                      .map((q) => (
                        <button key={q} onClick={() => submit(q)}>
                          {q}
                          <ArrowUpRight size={17} />
                        </button>
                      ))}
                  </section>
                )
              ) : (
                <Browse
                  key={view}
                  view={view}
                  state={state}
                  selectedId={source?.doc.id}
                  onShow={show}
                  onOpen={setSource}
                  report={setNotice}
                  onAdd={(doc) => {
                    setState((old) => ({ ...old, docs: [doc, ...old.docs.filter((d) => d.id !== doc.id)] }))
                    setView('Документы')
                    setSource({ doc, chunk: doc.chunks[0] })
                  }}
                />
              )}
            </div>
            {search && (
              <div className="composer">
                {active && (
                  <div className="examples">
                    {[0, 1, 2, 3, 25]
                      .filter((i) => state.examples[i] && state.examples[i] !== active.question)
                      .slice(0, 4)
                      .map((index) => (
                        <button
                          key={index}
                          title={state.examples[index]}
                          disabled={!!loading}
                          onClick={() => submit(state.examples[index])}
                        >
                          <ArrowUpRight size={14} />
                          {sampleNames[index]}
                        </button>
                      ))}
                  </div>
                )}
                <form
                  onSubmit={(e) => {
                    e.preventDefault()
                    submit(query)
                  }}
                >
                  <MessagesSquare size={19} />
                  <textarea
                    ref={input}
                    placeholder="Задайте вопрос по документам"
                    rows={1}
                    maxLength={600}
                    aria-label="Задайте вопрос по документам"
                    value={query}
                    disabled={!!loading}
                    onChange={(e) => setQuery(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                        e.preventDefault()
                        submit(query)
                      }
                    }}
                  />
                  <button
                    className="send"
                    aria-label="Отправить вопрос"
                    disabled={!query.trim() || !!loading}
                  >
                    <ArrowUp size={21} />
                  </button>
                </form>
                <p>Синтетические данные · Сверяйте ответы с оригиналами</p>
              </div>
            )}
          </main>
          {source && (
            <Reader
              key={source.chunk.id}
              source={source}
              close={() => {
                setSource(undefined)
                setExpanded(false)
              }}
              wide={expanded}
              onToggle={compact ? undefined : () => setExpanded(!expanded)}
            />
          )}
        </div>
      </div>
      {about && <About state={state} close={() => setAbout(false)} />}
      {notice && (
        <div className="notice" role="alert">
          {notice}
          <button className="icon" onClick={() => setNotice('')} aria-label="Скрыть сообщение">
            <X />
          </button>
        </div>
      )}
    </div>
  )
}

function App() {
  const [data, setData] = useState<State>()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    init()
      .then(setData)
      .catch(() => setFailed(true))
  }, [])
  if (data) return <Workspace initial={data} />
  return (
    <div className="splash">
      <img src={mark} alt="Горизонт" />
      {failed ? (
        <>
          <p>Не удалось открыть фонд документов.</p>
          <button className="primary" onClick={() => location.reload()}>
            Повторить
          </button>
        </>
      ) : (
        'Открываю документы…'
      )}
    </div>
  )
}

createRoot(document.getElementById('root')!).render(<App />)
