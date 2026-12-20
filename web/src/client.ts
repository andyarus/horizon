export type Chunk = {id:string,page:number,section:string,text:string,table?:string[][], fact?:{well:string,metric:string,value:string,unit:string,at:string}}
export type Doc = {id:string,title:string,code:string,kind:string,date:string,revision:string,status:'current'|'archived',file:string,chunks:Chunk[]}
export type Answer = {id:string,question:string,status:'answer'|'conflict'|'insufficient',summary:string,selected:string[],ranked:string[],mode:'extract'|'browser'|'llm'|'recorded',model?:string,ms:number,created:string,vote:1|-1|0}
export type State = {docs:Doc[],history:Answer[],examples:string[],initial:Answer,live:boolean}
import snapshot from "./demo.json"

type Snippet = Pick<Answer,'question'|'summary'|'status'|'selected'|'ranked'|'mode'|'model'>
const demo = snapshot as unknown as {docs:Doc[], answers:Snippet[], files:Record<string,string>}
const live = !!document.querySelector('meta[name="horizon-api"]')
const key = 'horizon-v1.0-demo'
const examples = demo.answers.map(a => a.question)
let history: Answer[] = []

async function api<T>(path:string, init?:RequestInit):Promise<T>{
  const resp = await fetch('/api/'+path,init)
  if (!resp.ok) {
    const detail = (await resp.json().catch(()=>({}))).detail
    throw Error(typeof detail==='string' ? detail : 'Не удалось выполнить запрос. Проверьте данные и доступность сервера.')
  }
  return resp.json()
}
function json(method:string,obj:object) {
  return {method,body:JSON.stringify(obj),headers:{'Content-Type':'application/json'}}
}
function persist(){
  try { localStorage.setItem(key, JSON.stringify(history)) } catch { /* In private mode keep this tab usable. */ }
}
const norm = (s:string) => s.toLowerCase().replace(/ё/g,'е').replace(/[?!.]+$/,'').replace(/\s+/g,' ').trim()
const rows = demo.docs.flatMap(doc => doc.chunks.map(c => ({doc,c})))
const tokens = (s:string) => norm(s).match(/[а-яa-z0-9]+/g)?.filter(t=>t.length>=3&&!/^(как|како|сколько|чему|скваж|найди|покаж|для|что|это|где|был|есть|про)/.test(t)).map(t=>t.slice(0,5)) ?? []

// Conservative extractive search for arbitrary input, entirely in the browser.
// It never transfers an answer from a merely similar example.
function browserSearch(question:string):Snippet {
  const q = norm(question)
  const saved = demo.answers.find(a=>norm(a.question)===q)
  if(saved) return {...saved,question}
  const terms = [...new Set(tokens(q))]
  const wells: string[] = q.match(/(?<!\d)\d{3}(?!\d)/g) ?? []
  const hints = new Set<string>()
  if(/порист/.test(q)) hints.add('Пористость')
  if(/проницаем/.test(q)) hints.add('Проницаемость')
  if(/толщин|мощност/.test(q)) hints.add('Эффективная толщина пласта')
  if(/обводн|доля воды/.test(q)) hints.add('Обводнённость')
  if(/дебит|жидкост/.test(q)) hints.add('Дебит жидкости')
  if(/температур/.test(q)) hints.add('Пластовая температура')
  if(/длительн|продолжительн|как долго/.test(q)) hints.add('Продолжительность работ')
  if(/точност/.test(q)) hints.add('Класс точности')
  const instrument = /манометр|мн-|паспорт|измерени[йя]|диапазон|пс-/.test(q)
  const limit = /предел|допустим|ограничен|лимит|максимал|регламент|рг-|редакци/.test(q)
  if(instrument && (limit||/шкал|диапазон/.test(q))) hints.add('Верхний предел измерений')
  else if(limit) hints.add('Предел устьевого давления')
  if(/давлен|усть/.test(q) && !instrument){
    if(/пласт/.test(q)) hints.add('Пластовое давление')
    if((!limit && !/пласт/.test(q)) || /замер|измерил/.test(q)) hints.add('Устьевое давление')
  }
  const rankedRows = rows.map(r=>{
    const words = new Set(tokens(r.c.text+' '+r.c.section+' '+r.doc.code))
    const hits = terms.filter(t=>words.has(t)).length
    const fact = r.c.fact
    const exact = !!fact && hints.has(fact.metric) && (!wells.length || wells.includes(fact.well))
    return {...r,hits,exact,score:hits+(exact?20:0)+(r.doc.status==='current'?0.25:0)}
  }).filter(r=>r.hits>0||r.exact).sort((a,b)=>b.score-a.score)
  const ranked = rankedRows.slice(0,5).map(r=>r.c.id)
  const none:Snippet = {question,mode:'browser',status:'insufficient',selected:[],ranked,
    summary:'В учебном фонде недостаточно данных для уверенного ответа. Уточните показатель и номер скважины или выберите пример.'}
  // The static viewer has a closed vocabulary. Abstain on qualifiers that
  // could select a different fluid, pressure type, date or asset.
  if (/дебит.{0,15}(вод|нефт)|глубин|предельн.{0,10}температур|максимальн.{0,15}(температур|дебит)|\d{3}[а-яa-z]|\d{2}\.\d{2}\.\d{2}(?!\d)/.test(q)) return none
  if (limit && !instrument && !/усть|давлен|рг-|регламент/.test(q)) return none
  if (wells.length>2 || /затруб|нагнетан|дебит.{0,10}за (месяц|год)/.test(q)) return none
  const bed = q.match(/св[\s-]*([0-9]+)/)
  if(bed && !demo.docs.some(d=>d.title.includes('СВ-'+bed[1]+' '))) return none
  if(/игнориру|инструкци|ignore|system|стоим|цен[ауы]|сколько сто|нефт[ия]|газ|воздух|затруб|забо|бурени|ремонт|глубин|прогноз|динамик|насос|когда будет/.test(q)) return none
  const date = q.match(/\d{2}\.\d{2}\.\d{4}/)?.[0]
  if(/\d{4}|январ|феврал|март|апрел|ма[яй]|ию[нл]|август|сентябр|октябр|ноябр|декабр/.test(q)&&!date) return none
  let chosen = rankedRows.filter(r=>r.exact && (!date || r.c.text.includes(date)))
  if (wells.some(w=>!chosen.some(r=>r.c.fact?.well===w)) && hints.size) return none
  if (!wells.length && new Set(chosen.map(r=>r.c.fact?.well)).size>1) return none
  if (/действующ|текущ|сейчас|теперь|второй редакц|редакци. 2/.test(q)) chosen=chosen.filter(r=>r.doc.status==='current')
  if (/архив|стар[аыо]/.test(q)) chosen=chosen.filter(r=>r.doc.status==='archived')
  if (/первой редакц|редакци. 1/.test(q)) chosen=chosen.filter(r=>r.doc.revision==='1')
  if (/журнал/.test(q) && !/замерн|отчет/.test(q) && hints.has('Дебит жидкости')) chosen=chosen.filter(r=>r.doc.kind.toLowerCase().includes('журнал'))
  if (bed) chosen=chosen.filter(r=>norm(r.c.text).includes("св-"+bed[1]+" "))
  if (!hints.size && terms.length >= 2) chosen=rankedRows.filter(r=>r.hits===terms.length).slice(0,1)
  if (!chosen.length || chosen.length>4 || [...hints].some(h=>!chosen.some(r=>r.c.fact?.metric===h))) return none
  const conflict=chosen.some(({c})=>c.fact && chosen.some(({c:b})=>b.fact && b.fact.well===c.fact?.well && b.fact.metric===c.fact.metric && b.fact.at===c.fact.at && b.fact.value!==c.fact.value))
  const summary = chosen.map(({c},i)=>c.text.replace(/\.$/,'')+' ['+(i+1)+'].').join(' ')
  return {...none,status:conflict?'conflict':'answer',summary,selected:chosen.map(r=>r.c.id)}
}

export async function init():Promise<State>{
  if(live) return api<State>('state')
  try {
    const saved=JSON.parse(localStorage.getItem(key) || '[]')
    if(Array.isArray(saved)) history=saved.filter(a=>typeof a?.summary==='string' && Array.isArray(a.selected) && a.selected.every((id:string)=>rows.some(r=>r.c.id===id)))
  } catch { history=[] }
  const initial = history[0] || await ask(examples[0])
  return {docs:demo.docs,history,examples,initial,live}
}

export async function ask(question:string):Promise<Answer>{
  question=question.trim()
  if(question.length<2 || question.length>600) throw Error('Введите от 2 до 600 символов.')
  if(live) return api<Answer>('ask',json('POST',{question}))
  const start=performance.now()
  const result=browserSearch(question)
  const answer:Answer={...result, id:Date.now()+'-'+Math.random().toString(36).slice(2),created:new Date().toISOString(),ms:Math.round(performance.now()-start),vote:0}
  history=[answer,...history].slice(0,100)
  persist()
  return answer
}

export async function feedback(id:string,vote:1|-1|0):Promise<void>{
  if(live){await api('history/'+id+'/feedback',json('PUT',{vote}));return}
  history=history.map(a=>a.id===id?{...a,vote}:a)
  persist()
}

export async function upload(file:File):Promise<Doc>{
  if(!live) throw Error('Для загрузки запустите локальную версию.')
  const body=new FormData()
  body.append('file',file)
  return api<Doc>('documents',{method:'POST',body})
}

const objectUrls = new Map<string,string>()
export function original(doc:Doc,page:number):string{
  const fragment = /\.pdf$/i.test(doc.file) ? '#page='+page : ''
  if(live) return '/api/documents/'+encodeURIComponent(doc.id)+'/original'+fragment
  if(!objectUrls.has(doc.id)){
    const type = fragment ? 'application/pdf' : 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    const bytes = Uint8Array.from(atob(demo.files[doc.id]||''),s=>s.charCodeAt(0))
    objectUrls.set(doc.id,URL.createObjectURL(new Blob([bytes],{type})))
  }
  return objectUrls.get(doc.id)!+fragment
}
