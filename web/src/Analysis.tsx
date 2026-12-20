import { useState } from 'react'
import {
  Check,
  ChevronRight,
  CircleAlert,
  Copy,
  FileQuestion,
  ListFilter,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react'
import type { Answer } from './client'
import { Dialog, FileType, formatDate, locator, modeLabel, revision, type Source } from './design'

type Props = {
  answer: Answer
  sourceMap: Map<string, Source>
  selectedId?: string
  onOpen: (source: Source) => void
  onVote: (value: Answer['vote']) => Promise<void>
  report: (msg: string) => void
  examples: string[]
  onAsk: (q: string) => void
}

function ValuePanel({
  sources,
  versions,
  conflict,
  onOpen,
}: {
  sources: Source[]
  versions: boolean
  conflict: boolean
  onOpen: Props['onOpen']
}) {
  const pair = versions ? [...sources].sort((a, b) => a.doc.date.localeCompare(b.doc.date)) : sources
  const [a, b] = pair.map((s) => s.chunk.fact!)
  const diff = Number(b.value.replace(',', '.')) - Number(a.value.replace(',', '.'))
  return (
    <div className={'comparison' + (conflict ? ' warning' : '')}>
      {pair.map(({ doc, chunk }) => (
        <button
          key={chunk.id}
          onClick={() => onOpen({ doc, chunk })}
          title={'Перейти к источнику · ' + doc.code}
        >
          <span>
            {versions
              ? 'Редакция ' + doc.revision
              : conflict
                ? doc.code
                : a.well !== b.well
                  ? 'Скважина ' + chunk.fact!.well
                  : chunk.fact!.metric}
          </span>
          <strong>
            {chunk.fact!.value} <em>{chunk.fact!.unit}</em>
          </strong>
          <small>{formatDate(chunk.fact!.at || doc.date)}</small>
        </button>
      ))}
      <div className="transition">
        {versions && Number.isFinite(diff) ? (
          <>
            <svg viewBox="0 0 144 52" aria-hidden="true">
              <defs>
                <linearGradient id="signal" x2="100%" y2="0%">
                  <stop stopColor="#94acbc" />
                  <stop offset="1" stopColor="#028576" />
                </linearGradient>
              </defs>
              <g transform={diff > 0 ? 'translate(0 52) scale(1 -1)' : undefined}>
                <path
                  d="M6 10H42 C70 10,74 42,102 42H138"
                  stroke="url(#signal)"
                  strokeWidth="2.25"
                  fill="none"
                />
                <circle cx="6" cy="10" r="4" fill="#95aebe" />
                <circle cx="138" cy="42" r="4" fill="#028576" />
              </g>
            </svg>
            <strong>
              {diff > 0 ? '+' : ''}
              {diff.toLocaleString('ru-RU').replace('-', '−')} {a.unit}
            </strong>
          </>
        ) : conflict ? (
          <CircleAlert size={25} />
        ) : (
          <i className="data-divider" aria-hidden="true" />
        )}
      </div>
    </div>
  )
}

function CiteText({
  text,
  ids,
  sourceMap,
  onOpen,
}: {
  text: string
  ids: string[]
  sourceMap: Props['sourceMap']
  onOpen: Props['onOpen']
}) {
  return (
    <p className="summary">
      {text.split(/(\[\d+\]|\d+(?:[.,]\d+)?\s*(?:МПа|м³\/сут|ч(?![а-яА-Я])|°С|°C|мД|%))/g).map((part, i) => {
        const idx = /^\[(\d+)\]$/.exec(part)
        const source = idx && sourceMap.get(ids[Number(idx[1]) - 1])
        if (source)
          return (
            <button
              key={i}
              className="citation"
              aria-label={'Открыть цитату ' + idx[1]}
              title={source.chunk.text}
              onClick={() => onOpen(source)}
            >
              {idx[1]}
            </button>
          )
        return i % 2 ? <strong key={i}>{part}</strong> : part
      })}
    </p>
  )
}

export function Analysis({ answer, sourceMap, selectedId, onOpen, onVote, report, examples, onAsk }: Props) {
  const [audit, setAudit] = useState(false)
  const [pending, setPending] = useState(false)
  const [copied, setCopied] = useState(false)
  const sources = answer.selected.map((id) => sourceMap.get(id)).filter((s): s is Source => !!s)
  const pair = sources.length === 2 && sources.every((s) => !!s.chunk.fact)
  const versions =
    pair &&
    sources[0].doc.code === sources[1].doc.code &&
    sources[0].doc.revision !== sources[1].doc.revision &&
    sources[0].chunk.fact!.metric === sources[1].chunk.fact!.metric
  const conflict = answer.status === 'conflict' && !versions
  const empty = answer.status === 'insufficient'
  const label = versions
    ? 'Смена редакции'
    : conflict
      ? 'Данные расходятся'
      : empty
        ? 'Недостаточно данных'
        : 'Ответ по документам'
  const StatusIcon = empty ? FileQuestion : conflict ? CircleAlert : Sparkles

  async function vote(value: 1 | -1) {
    setPending(true)
    try {
      await onVote(answer.vote === value ? 0 : value)
    } finally {
      setPending(false)
    }
  }

  async function copy() {
    const refs = sources.map(
      ({ doc, chunk }, i) =>
        '[' +
        (i + 1) +
        '] ' +
        [doc.title, doc.code, revision(doc), locator(doc, chunk.page), chunk.section]
          .filter(Boolean)
          .join(', ') +
        '\n«' +
        chunk.text +
        '»',
    )
    try {
      await navigator.clipboard.writeText([answer.question, answer.summary, ...refs].join('\n\n'))
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      report('Браузер запретил копирование. Выделите нужный текст вручную.')
    }
  }
  return (
    <section className="analysis">
      <h1>{answer.question}</h1>
      <div className={'result-label' + (conflict ? ' conflict' : empty ? ' empty' : '')}>
        <StatusIcon size={18} />
        <h2>{label}</h2>
        <span>{modeLabel(answer)}</span>
      </div>
      <CiteText text={answer.summary} ids={answer.selected} sourceMap={sourceMap} onOpen={onOpen} />
      {pair && !empty && <ValuePanel {...{ sources, versions, conflict, onOpen }} />}
      {sources.length > 0 && (
        <>
          <h3 className="source-title">
            Источники <span>{sources.length}</span>
          </h3>
          <div className="sources">
            {sources.map(({ doc, chunk }, index) => (
              <button
                className={'source' + (selectedId === chunk.id ? ' current' : '')}
                key={chunk.id}
                aria-label={'Источник ' + (index + 1) + '. ' + doc.title + ', ' + revision(doc)}
                title={chunk.text}
                onClick={() => onOpen({ doc, chunk })}
              >
                <span className="source-n">{index + 1}</span>
                <FileType doc={doc} />
                <span className="source-name">
                  <b>{doc.title}</b>
                  <small>
                    {[
                      doc.code,
                      revision(doc),
                      locator(doc, chunk.page),
                      sources.some(
                        (s) => s.doc.id === doc.id && s.chunk.page === chunk.page && s.chunk.id !== chunk.id,
                      )
                        ? chunk.section
                        : '',
                      doc.status === 'archived' ? 'Архив' : '',
                    ]
                      .filter(Boolean)
                      .join('  ·  ')}
                  </small>
                </span>
                <ChevronRight size={17} />
              </button>
            ))}
          </div>
        </>
      )}
      <div className="answer-actions">
        <span>{answer.vote ? 'Оценка сохранена' : 'Ответ полезен?'}</span>
        <button
          aria-label="Полезно"
          aria-pressed={answer.vote === 1}
          disabled={pending}
          className="icon"
          onClick={() => vote(1)}
        >
          <ThumbsUp />
        </button>
        <button
          aria-label="Не полезно"
          aria-pressed={answer.vote === -1}
          disabled={pending}
          className="icon"
          onClick={() => vote(-1)}
        >
          <ThumbsDown />
        </button>
        <i />
        <button
          className="icon"
          onClick={copy}
          aria-label="Скопировать ответ с источниками"
          title="Скопировать ответ с источниками"
        >
          {copied ? <Check /> : <Copy />}
        </button>
        {answer.ranked.length > 0 && (
          <button className="rank" onClick={() => setAudit(true)}>
            <ListFilter size={16} />
            Выдача
          </button>
        )}
      </div>
      {empty && (
        <div className="alternatives">
          <h3>Какие данные есть в фонде</h3>
          {[26, 13, 28].map(
            (i) =>
              examples[i] && (
                <button key={i} onClick={() => onAsk(examples[i])}>
                  {examples[i]}
                  <ChevronRight size={16} />
                </button>
              ),
          )}
        </div>
      )}
      {audit && (
        <Dialog title="Результаты поиска" close={() => setAudit(false)}>
          <p>Порядок фрагментов после ранжирования. Отметкой выделены цитаты, использованные в ответе.</p>
          {answer.ranked.map((id, i) => {
            const s = sourceMap.get(id)
            return (
              s && (
                <button
                  className="hit"
                  key={id}
                  onClick={() => {
                    setAudit(false)
                    onOpen(s)
                  }}
                >
                  <span>
                    {i + 1}. {s.doc.code} · {revision(s.doc)} · {locator(s.doc, s.chunk.page)}{' '}
                    {answer.selected.includes(id) && <Check size={16} />}
                  </span>
                  {s.chunk.text}
                </button>
              )
            )
          })}
        </Dialog>
      )}
    </section>
  )
}
