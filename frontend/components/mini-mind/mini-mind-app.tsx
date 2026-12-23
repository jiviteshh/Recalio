'use client'

import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft, ArrowRight, Brain, CalendarDays, Check, CircleHelp, Copy,
  Clock3, Eye, EyeOff, FileText, LogOut, Plus, Search, ChevronDown,
  Settings, Sparkles, ThumbsDown, ThumbsUp, Trash2, X,
} from 'lucide-react'

type Memory = {
  id: string
  content: string
  created_at: string
  updated_at: string
  is_sensitive: boolean
  event_date: string | null
  event_time: string | null
  event_timezone: string
  event_description: string | null
  event_confirmed: boolean
}
type SearchStatus = 'supported' | 'partial' | 'ambiguous' | 'conflict' | 'not_found'
type AnswerSection = { heading: string; text: string; sources: Memory[] }
type Feedback = { feedback_type: 'up' | 'down'; reason: string | null; explanation: string | null }
type SearchResult = {
  answer: string
  found: boolean
  status: SearchStatus
  sources: Memory[]
  conversation_id?: string
  answer_message_id?: string
  sections?: AnswerSection[]
  sensitive_memory_ids?: string[]
  feedback?: Feedback | null
}
type SearchTurn = { question: string; result: SearchResult }
type Conversation = { id: string; messages: unknown[] }
type DateUpdate = {
  event_date: string | null
  event_time: string | null
  timezone_name: string
  event_description: string | null
}
type Section = 'home' | 'add' | 'search' | 'memories' | 'settings'
type User = { id: string; email: string }
type DuplicateCategory = 'exact_duplicate' | 'covered_by_existing' | 'adds_information' | 'potential_conflict' | 'uncertain_overlap'
type DuplicateCandidate = {
  memory: Memory
  category: DuplicateCategory
  explanation: string
  message: string
  submittedContent: string
  idempotencyKey: string
}
type Toast = { id: number; message: string }

const MEMORY_PAGE_SIZE = 100

const examples = [
  'Where did I keep my house documents?',
  'Who has my spare bike key?',
  'What project idea did I save?',
  'What important dates did I mention?',
]

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      credentials: 'include',
      headers: { 'Content-Type': 'application/json', ...init?.headers },
    })
  } catch {
    throw new Error('Network connection failed. Check your connection and try again.')
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/auth/')) {
      window.dispatchEvent(new Event('recallio:auth-expired'))
    }
    const detail = payload?.detail
    const validationMessage = Array.isArray(detail)
      ? detail
        .map((issue) => issue && typeof issue.msg === 'string' ? issue.msg : null)
        .filter((message): message is string => message !== null)
        .join(' ')
      : null
    const fallback = response.status >= 500
      ? 'Recallio’s API is unavailable. Check the backend setup and try again.'
      : 'Something went wrong. Please try again.'
    const message = typeof detail === 'string'
      ? detail
      : typeof detail?.message === 'string'
        ? detail.message
        : validationMessage || fallback
    const error = new Error(message) as Error & { payload?: unknown; status?: number }
    error.payload = payload
    error.status = response.status
    throw error
  }
  return payload as T
}

function friendlyDate(value: string) {
  return new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit' }).format(new Date(value))
}

function searchStatusMessage(status: SearchStatus) {
  switch (status) {
    case 'supported': return 'Answer supported by saved memory.'
    case 'partial': return 'Partial match: some requested information was not found.'
    case 'ambiguous': return 'Please clarify what you are referring to.'
    case 'conflict': return 'Conflicting information found in your saved memories.'
    case 'not_found': return ''
  }
}

function isMemory(value: unknown): value is Memory {
  return typeof value === 'object' && value !== null
    && 'id' in value && typeof value.id === 'string'
    && 'content' in value && typeof value.content === 'string'
    && 'created_at' in value && typeof value.created_at === 'string'
    && 'updated_at' in value && typeof value.updated_at === 'string'
}

function getDuplicateMemory(error: unknown): Omit<DuplicateCandidate, 'submittedContent' | 'idempotencyKey'> | null {
  if (!(error instanceof Error)) return null
  const payload = (error as Error & { payload?: unknown }).payload
  if (typeof payload !== 'object' || payload === null || !('detail' in payload)) return null
  const detail = payload.detail
  if (typeof detail !== 'object' || detail === null || !('code' in detail) || !['exact_duplicate', 'memory_overlap'].includes(String(detail.code)) || !('existing_memory' in detail)) return null
  if (!('category' in detail) || !['exact_duplicate', 'covered_by_existing', 'adds_information', 'potential_conflict', 'uncertain_overlap'].includes(String(detail.category))) return null
  return isMemory(detail.existing_memory)
    ? {
      memory: detail.existing_memory,
      category: detail.category as DuplicateCategory,
      explanation: 'explanation' in detail && typeof detail.explanation === 'string'
        ? detail.explanation
        : 'These memories may contain overlapping information.',
      message: 'message' in detail && typeof detail.message === 'string'
        ? detail.message
        : "You've already saved something similar. Would you like to update that memory?",
    }
    : null
}

function IconButton({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return <button className="icon-button" aria-label={label} onClick={onClick}>{children}</button>
}

function MemoryRow({
  memory,
  isRevealed,
  onEdit,
  onDelete,
  onReveal,
  onHide,
}: {
  memory: Memory
  isRevealed: boolean
  onEdit: () => void
  onDelete: () => void
  onReveal: () => void
  onHide: () => void
}) {
  return (
    <article className="memory-row">
      <div className="memory-copy">
        <p>{memory.content}</p>
        <span><Clock3 size={13} /> Saved {friendlyDate(memory.created_at)}{memory.is_sensitive ? ' · Sensitive' : ''}</span>
      </div>
      <div className="memory-actions">
        {memory.is_sensitive
          ? <>
            <IconButton label={isRevealed ? 'Hide sensitive memory' : 'Reveal sensitive memory'} onClick={isRevealed ? onHide : onReveal}>{isRevealed ? <EyeOff size={16} /> : <Eye size={16} />}</IconButton>
            {isRevealed && <IconButton label="Edit memory" onClick={onEdit}><FileText size={16} /></IconButton>}
          </>
          : <IconButton label="Edit memory" onClick={onEdit}><FileText size={16} /></IconButton>}
        <IconButton label="Delete memory" onClick={onDelete}><Trash2 size={16} /></IconButton>
      </div>
    </article>
  )
}

function SourceMemories({ memories, onOpen }: { memories: Memory[]; onOpen: (memory: Memory) => void }) {
  const cards = memories.map((memory) => (
    <article className="source-item" key={memory.id}>
      <p>{memory.content}</p>
      <span>
        <Clock3 size={13} />
        Saved {friendlyDate(memory.created_at)} · Updated {friendlyDate(memory.updated_at)}
      </span>
      <button className="source-open" type="button" onClick={() => onOpen(memory)}>Open memory</button>
    </article>
  ))

  if (memories.length > 1) {
    return (
      <details className="source-disclosure">
        <summary>Based on {memories.length} saved memories</summary>
        <div className="sources">{cards}</div>
      </details>
    )
  }

  return <div className="sources"><span>BASED ON YOUR SAVED MEMORY</span>{cards}</div>
}

function DateMemoryCard({
  memory,
  busy,
  onSave,
}: {
  memory: Memory
  busy: boolean
  onSave: (memoryId: string, update: DateUpdate) => void
}) {
  const [eventDate, setEventDate] = useState(memory.event_date ?? '')
  const [eventTime, setEventTime] = useState(memory.event_time?.slice(0, 5) ?? '')
  const [timezoneName, setTimezoneName] = useState(memory.event_timezone || 'UTC')
  const [description, setDescription] = useState(memory.event_description ?? memory.content)

  useEffect(() => {
    setEventDate(memory.event_date ?? '')
    setEventTime(memory.event_time?.slice(0, 5) ?? '')
    setTimezoneName(memory.event_timezone || 'UTC')
    setDescription(memory.event_description ?? memory.content)
  }, [memory])

  return (
    <article className="date-memory-card">
      <div className="date-memory-summary">
        <span><CalendarDays size={14} /> {eventDate}{eventTime ? ` · ${eventTime}` : ''} · {timezoneName}</span>
        <p>{memory.is_sensitive ? 'Sensitive memory' : description}</p>
      </div>
      <details className="date-editor">
        <summary>Review or correct date</summary>
        <form onSubmit={(event) => {
          event.preventDefault()
          onSave(memory.id, {
            event_date: eventDate || null,
            event_time: eventTime || null,
            timezone_name: timezoneName,
            event_description: description || null,
          })
        }}>
          <label>Date<input type="date" value={eventDate} onChange={(event) => setEventDate(event.target.value)} /></label>
          <label>Time (optional)<input type="time" value={eventTime} onChange={(event) => setEventTime(event.target.value)} /></label>
          <label>Timezone<input value={timezoneName} onChange={(event) => setTimezoneName(event.target.value)} maxLength={64} placeholder="UTC" /></label>
          <label>What is this date for?<input value={description} onChange={(event) => setDescription(event.target.value)} maxLength={1000} /></label>
          <button className="secondary-button" type="submit" disabled={busy || !timezoneName.trim()}>{busy ? 'Saving…' : 'Save date'}</button>
        </form>
      </details>
    </article>
  )
}

export function MiniMindApp() {
  const [section, setSection] = useState<Section>('home')
  const [user, setUser] = useState<User | null>(null)
  const [authReady, setAuthReady] = useState(false)
  const [authMode, setAuthMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [authBusy, setAuthBusy] = useState(false)
  const [memories, setMemories] = useState<Memory[]>([])
  const [hasMoreMemories, setHasMoreMemories] = useState(false)
  const [memoryBusy, setMemoryBusy] = useState(false)
  const [content, setContent] = useState('')
  const [isSensitive, setIsSensitive] = useState(false)
  const [pendingCreateRequest, setPendingCreateRequest] = useState<{ content: string; idempotencyKey: string } | null>(null)
  const [editing, setEditing] = useState<Memory | null>(null)
  const [filter, setFilter] = useState('')
  const [dateMemories, setDateMemories] = useState<Memory[]>([])
  const [datesBusy, setDatesBusy] = useState(false)
  const [showDates, setShowDates] = useState(false)
  const [revealedMemoryIds, setRevealedMemoryIds] = useState<Set<string>>(new Set())
  const [question, setQuestion] = useState('')
  const [searchTurns, setSearchTurns] = useState<SearchTurn[]>([])
  const [searchBusy, setSearchBusy] = useState(false)
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [conversationBusy, setConversationBusy] = useState(false)
  const [revealedSearchMemories, setRevealedSearchMemories] = useState<Record<string, Memory>>({})
  const [feedbackBusy, setFeedbackBusy] = useState<string | null>(null)
  const [duplicateCandidate, setDuplicateCandidate] = useState<DuplicateCandidate | null>(null)
  const duplicateDialogRef = useRef<HTMLElement | null>(null)
  const accountMenuRef = useRef<HTMLDetailsElement | null>(null)
  const [toast, setToast] = useState<Toast | null>(null)
  const [error, setError] = useState('')
  const memoryFormRef = useRef<HTMLFormElement | null>(null)
  const memoryTextareaRef = useRef<HTMLTextAreaElement | null>(null)
  const searchRequestIdRef = useRef(0)
  const toastSequence = useRef(0)

  const loadMemories = useCallback(async () => {
    setMemoryBusy(true)
    try {
      const data = await request<Memory[]>(`/memories?limit=${MEMORY_PAGE_SIZE}&offset=0`)
      setMemories(data)
      setRevealedMemoryIds(new Set())
      setHasMoreMemories(data.length === MEMORY_PAGE_SIZE)
      setError('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load your memories.')
    } finally { setMemoryBusy(false) }
  }, [])

  const loadDatedMemories = useCallback(async () => {
    setDatesBusy(true)
    try {
      const data = await request<Memory[]>('/memories/dates')
      setDateMemories(data)
      setError('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load saved dates.')
    } finally { setDatesBusy(false) }
  }, [])

  const loadMoreMemories = useCallback(async () => {
    if (memoryBusy || !hasMoreMemories) return
    setMemoryBusy(true)
    try {
      const page = await request<Memory[]>(`/memories?limit=${MEMORY_PAGE_SIZE}&offset=${memories.length}`)
      setMemories((current) => [...current, ...page])
      setHasMoreMemories(page.length === MEMORY_PAGE_SIZE)
      setError('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not load more memories.')
    } finally { setMemoryBusy(false) }
  }, [hasMoreMemories, memories.length, memoryBusy])

  useEffect(() => {
    request<User>('/auth/me').then(setUser).catch((cause) => {
      setUser(null)
      if (cause instanceof Error && (cause as Error & { status?: number }).status === 401) {
        if (cause.message.includes('expired')) setError('Your session expired. Please sign in again.')
      } else {
        setError('Recallio couldn’t reach its service. Please try again in a moment.')
      }
    }).finally(() => setAuthReady(true))
  }, [])

  useEffect(() => {
    function handleShortcut(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        navigateTo('search')
      }
    }
    window.addEventListener('keydown', handleShortcut)
    return () => window.removeEventListener('keydown', handleShortcut)
  }, [])

  useEffect(() => {
    function handleExpiredSession() {
      setUser(null)
      setMemories([])
      setHasMoreMemories(false)
      setSearchTurns([])
      setConversationId(null)
      setDateMemories([])
      setRevealedSearchMemories({})
      navigateTo('home')
      setError('Your session expired. Please sign in again.')
    }
    window.addEventListener('recallio:auth-expired', handleExpiredSession)
    return () => window.removeEventListener('recallio:auth-expired', handleExpiredSession)
  }, [])

  useEffect(() => { if (user) void loadMemories() }, [user, loadMemories])

  useEffect(() => {
    if (duplicateCandidate) {
      duplicateDialogRef.current?.querySelector<HTMLButtonElement>('.duplicate-actions button:not([disabled])')?.focus()
    }
  }, [duplicateCandidate])

  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(null), 3500)
    return () => window.clearTimeout(timer)
  }, [toast])

  useEffect(() => {
    const textarea = memoryTextareaRef.current
    if (!textarea) return
    textarea.style.height = 'auto'
    const maxHeight = Math.floor(window.innerHeight * 0.45)
    textarea.style.height = `${Math.min(textarea.scrollHeight, maxHeight)}px`
    textarea.style.overflowY = textarea.scrollHeight > maxHeight ? 'auto' : 'hidden'
  }, [content, section])

  function showToast(message: string) {
    toastSequence.current += 1
    setToast({ id: toastSequence.current, message })
  }

  function navigateTo(nextSection: Section) {
    if (section === 'search' && nextSection !== 'search') {
      searchRequestIdRef.current += 1
      setSearchBusy(false)
      setQuestion('')
      setSearchTurns([])
      setConversationId(null)
      setRevealedSearchMemories({})
    }
    setToast(null)
    if (accountMenuRef.current) accountMenuRef.current.open = false
    setSection(nextSection)
  }

  function openSearch(prefill = '') {
    setQuestion(prefill)
    navigateTo('search')
  }

  function startAddMemory() {
    setEditing(null)
    setContent('')
    setIsSensitive(false)
    navigateTo('add')
  }

  async function copyAnswer(answer: string) {
    try {
      await navigator.clipboard.writeText(answer)
      showToast('Answer copied.')
    } catch {
      setError('Could not copy the answer. Check your browser clipboard permissions.')
    }
  }

  const shownMemories = useMemo(() => memories.filter((memory) => memory.content.toLocaleLowerCase().includes(filter.toLocaleLowerCase())), [memories, filter])

  async function submitAuth(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(''); setAuthBusy(true)
    try {
      const result = await request<{ user: User }>(`/auth/${authMode === 'register' ? 'register' : 'login'}`, { method: 'POST', body: JSON.stringify({ email, password }) })
      setUser(result.user)
      showToast(authMode === 'register' ? 'Your account is ready.' : 'Welcome back.')
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Unable to sign in.') }
    finally { setAuthBusy(false) }
  }

  async function saveMemory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (memoryBusy) return
    if (!content.trim()) {
      setError('Write something you want to remember.')
      return
    }
    setError(''); setToast(null); setMemoryBusy(true)
    const pendingRequest = editing
      ? null
      : pendingCreateRequest?.content === content
        ? pendingCreateRequest
        : { content, idempotencyKey: crypto.randomUUID() }
    if (pendingRequest) setPendingCreateRequest(pendingRequest)
    try {
      const timezoneName = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
      if (editing) await request(`/memories/${editing.id}`, {
        method: 'PUT',
        body: JSON.stringify({ content, is_sensitive: isSensitive, timezone_name: timezoneName }),
      })
      else await request('/memories', {
        method: 'POST',
        headers: { 'Idempotency-Key': pendingRequest!.idempotencyKey },
        body: JSON.stringify({ content, is_sensitive: isSensitive, timezone_name: timezoneName }),
      })
      setPendingCreateRequest(null)
      setContent(''); setEditing(null)
      setIsSensitive(false)
      await loadMemories()
      navigateTo(editing ? 'memories' : 'home')
      showToast(editing ? 'Memory updated.' : 'Memory saved successfully.')
    } catch (cause) {
      const duplicate = getDuplicateMemory(cause)
      if (duplicate) {
        setDuplicateCandidate({
          memory: duplicate.memory,
          category: duplicate.category,
          explanation: duplicate.explanation,
          message: duplicate.message,
          submittedContent: content,
          idempotencyKey: pendingRequest!.idempotencyKey,
        })
        return
      }
      setError(cause instanceof Error ? cause.message : 'Could not save your memory.')
    }
    finally { setMemoryBusy(false) }
  }

  async function resolveDuplicate(choice: 'keep' | 'update' | 'separate') {
    if (!duplicateCandidate || memoryBusy) return
    const candidate = duplicateCandidate
    if (choice === 'keep') {
      setDuplicateCandidate(null)
      setPendingCreateRequest(null)
      setContent('')
      setEditing(null)
      setIsSensitive(false)
      navigateTo('home')
      return
    }
    setError(''); setToast(null); setMemoryBusy(true)
    try {
      if (choice === 'update') {
        await request(`/memories/${candidate.memory.id}`, {
          method: 'PUT',
          body: JSON.stringify({ content: candidate.submittedContent, is_sensitive: isSensitive }),
        })
      } else {
        await request('/memories', {
          method: 'POST',
          headers: { 'Idempotency-Key': candidate.idempotencyKey },
          body: JSON.stringify({
            content: candidate.submittedContent,
            allow_duplicate: true,
            is_sensitive: isSensitive,
            timezone_name: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
          }),
        })
      }
      setPendingCreateRequest(null)
      setDuplicateCandidate(null); setContent(''); setEditing(null)
      setIsSensitive(false)
      await loadMemories()
      navigateTo('home')
      showToast(choice === 'update' ? 'Memory updated. Its previous version was preserved.' : 'Memory saved separately.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save your memory.')
    } finally { setMemoryBusy(false) }
  }

  async function deleteMemory(memory: Memory) {
    if (!window.confirm('Delete this memory? This can’t be undone.')) return
    setError(''); setToast(null)
    try { await request(`/memories/${memory.id}`, { method: 'DELETE' }); setMemories((current) => current.filter((item) => item.id !== memory.id)); showToast('Memory deleted.') }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Could not delete this memory.') }
  }

  async function searchBrain(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); if (!question.trim() || searchBusy) return
    const submittedQuestion = question.trim()
    const requestId = ++searchRequestIdRef.current
    setSearchBusy(true); setError('')
    try {
      const answer = await request<SearchResult>('/brain/search', {
        method: 'POST',
        body: JSON.stringify({
          question: submittedQuestion,
          conversation_id: conversationId || undefined,
          timezone_name: Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
        }),
      })
      if (requestId !== searchRequestIdRef.current) return
      setSearchTurns((current) => [...current, { question: submittedQuestion, result: answer }])
      if (answer.conversation_id) setConversationId(answer.conversation_id)
      setQuestion('')
    } catch (cause) {
      if (requestId !== searchRequestIdRef.current) return
      setError(cause instanceof Error ? cause.message : 'Search could not be completed.')
    } finally {
      if (requestId === searchRequestIdRef.current) setSearchBusy(false)
    }
  }

  async function startNewConversation() {
    if (conversationBusy || searchBusy) return
    setConversationBusy(true)
    setError('')
    try {
      const previousConversationId = conversationId
      const created = await request<Conversation>('/brain/conversations', { method: 'POST' })
      setConversationId(created.id)
      setSearchTurns([])
      setRevealedSearchMemories({})
      if (previousConversationId) {
        try {
          await request(`/brain/conversations/${previousConversationId}`, { method: 'DELETE' })
        } catch {
          setError('A new conversation started, but the previous conversation could not be cleared.')
        }
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not start a new conversation.')
    } finally { setConversationBusy(false) }
  }

  async function sendFeedback(messageId: string | undefined, feedbackType: 'up' | 'down') {
    if (!messageId || feedbackBusy) return
    setFeedbackBusy(messageId)
    setError('')
    try {
      const feedback = await request<Feedback>('/brain/feedback', {
        method: 'PUT',
        body: JSON.stringify({ message_id: messageId, feedback_type: feedbackType }),
      })
      setSearchTurns((current) => current.map((turn) => turn.result.answer_message_id === messageId
        ? { ...turn, result: { ...turn.result, feedback } }
        : turn))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not save answer feedback.')
    } finally { setFeedbackBusy(null) }
  }

  async function revealMemory(memory: Memory) {
    if (memory.is_sensitive && !window.confirm('Reveal this sensitive memory on your screen?')) return
    setError('')
    try {
      const revealed = await request<Memory>(`/memories/${memory.id}/reveal`, {
        method: 'POST',
        body: JSON.stringify({ confirmed: true }),
      })
      setMemories((current) => current.map((item) => item.id === memory.id ? revealed : item))
      setRevealedMemoryIds((current) => new Set(current).add(memory.id))
      setRevealedSearchMemories((current) => ({ ...current, [memory.id]: revealed }))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not reveal this memory.')
    }
  }

  function hideMemory(memoryId: string) {
    setMemories((current) => current.map((item) => item.id === memoryId ? { ...item, content: 'Sensitive memory' } : item))
    setRevealedMemoryIds((current) => {
      const next = new Set(current)
      next.delete(memoryId)
      return next
    })
    setRevealedSearchMemories((current) => {
      const next = { ...current }
      delete next[memoryId]
      return next
    })
  }

  async function saveMemoryDate(memoryId: string, update: DateUpdate) {
    setDatesBusy(true)
    setError('')
    try {
      const updated = await request<Memory>(`/memories/${memoryId}/date`, {
        method: 'PUT',
        body: JSON.stringify(update),
      })
      setDateMemories((current) => update.event_date
        ? current.map((memory) => memory.id === memoryId ? updated : memory)
        : current.filter((memory) => memory.id !== memoryId))
      setMemories((current) => current.map((memory) => memory.id === memoryId ? updated : memory))
      showToast(update.event_date ? 'Date details updated.' : 'Date removed.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not update date details.')
    } finally { setDatesBusy(false) }
  }

  async function signOut() {
    setError('')
    try {
      await request('/auth/logout', { method: 'POST' })
      setUser(null); setMemories([]); setHasMoreMemories(false); setPendingCreateRequest(null); setDuplicateCandidate(null); setSearchTurns([]); setConversationId(null); setDateMemories([]); setRevealedSearchMemories({}); navigateTo('home'); setToast(null)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not sign out. Please try again.')
    }
  }

  async function deleteAccount() {
    if (!window.confirm('Delete your account and all saved memories? This cannot be undone.')) return
    setError('')
    try {
      await request('/auth/account', { method: 'DELETE' })
      setUser(null); setMemories([]); setHasMoreMemories(false); setPendingCreateRequest(null); setDuplicateCandidate(null); setSearchTurns([]); setConversationId(null); setDateMemories([]); setRevealedSearchMemories({}); navigateTo('home'); showToast('Your account and memories have been deleted.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not delete your account. Please try again.')
    }
  }

  function editMemory(memory: Memory) {
    if (memory.is_sensitive && !revealedMemoryIds.has(memory.id)) {
      setError('Reveal the sensitive memory before editing it.')
      return
    }
    setEditing(memory)
    setContent(memory.content)
    setIsSensitive(memory.is_sensitive)
    setError('')
    navigateTo('add')
  }

  if (!authReady) return <main className="loading-screen"><div className="brand-mark"><Brain size={21} /></div><span>Opening your memory…</span></main>

  if (!user) return (
    <main className="auth-screen"><div className="auth-panel">
      <a className="brand" href="#home"><span className="brand-mark"><Brain size={21} /></span><span>Recallio</span></a>
      <div className="auth-intro"><span className="eyebrow">A LITTLE MORE HEADSPACE</span><h1>Your mind has enough to remember.</h1><p>Save anything worth remembering. Find it whenever you need it.</p></div>
      <form className="auth-form" onSubmit={submitAuth}>
        <h2>{authMode === 'login' ? 'Welcome back' : 'Create your account'}</h2>
        <label htmlFor="email">Email address</label><input id="email" type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required maxLength={254} />
        <label htmlFor="password">Password</label><input id="password" type="password" autoComplete={authMode === 'login' ? 'current-password' : 'new-password'} value={password} onChange={(event) => setPassword(event.target.value)} required minLength={10} maxLength={128} />
        {error && <p className="inline-error" role="alert">{error}</p>}
        <button className="primary-button full-button" disabled={authBusy}>{authBusy ? 'Please wait…' : authMode === 'login' ? 'Sign in' : 'Create account'}<ArrowRight size={16} /></button>
        <p className="auth-toggle">{authMode === 'login' ? 'New to Recallio?' : 'Already have an account?'} <button type="button" onClick={() => { setAuthMode(authMode === 'login' ? 'register' : 'login'); setError('') }}>{authMode === 'login' ? 'Create an account' : 'Sign in'}</button></p>
      </form>
      <p className="auth-footnote"><Check size={14} /> Your memories are private to your account.</p>
    </div><div className="auth-aside"><div className="aside-orbit"><div className="orbit-center"><Brain size={34} strokeWidth={1.3} /></div><span className="orbit-dot dot-one" /><span className="orbit-dot dot-two" /><span className="orbit-dot dot-three" /></div><p>Tell Recallio once.<br />Ask it whenever you need.</p></div></main>
  )

  return <div className="app-shell">
    <main className="main-area">
      <header className="topbar">
      <a className="brand topbar-brand" href="#home" onClick={(event) => { event.preventDefault(); navigateTo('home') }}><span className="brand-mark"><Brain size={21} /></span><span>Recallio</span></a>
      <nav className="top-nav" aria-label="Main navigation">
        <button className={`top-nav-item ${section === 'memories' ? 'active' : ''}`} aria-label="All Memories" title="All Memories" onClick={() => navigateTo('memories')}><FileText size={17} /><span className="top-nav-label">Memories</span><span className="nav-count">{hasMoreMemories ? `${memories.length}+` : memories.length}</span></button>
      </nav>
      <details ref={accountMenuRef} className="account-menu">
        <summary className="account-summary" aria-label={`Account: ${user.email}`}><span className="avatar">{user.email[0].toUpperCase()}</span><span className="account-email">{user.email}</span><ChevronDown size={14} /></summary>
        <div className="account-popover">
          <div className="account-popover-user"><strong>{user.email}</strong><span>Personal account</span></div>
          <button className={section === 'settings' ? 'active' : ''} onClick={() => navigateTo('settings')}><Settings size={16} /> Settings</button>
          <button onClick={() => void signOut()}><LogOut size={16} /> Sign out</button>
        </div>
      </details>
      </header>
      <div className="content-wrap">
        {toast && <div className="toast-region"><div key={toast.id} className="toast" role="status"><Check size={15} /><span>{toast.message}</span><button aria-label="Dismiss notification" onClick={() => setToast(null)}><X size={15} /></button></div></div>}
        {error && <div className="error-banner" role="alert"><CircleHelp size={16} /><span>{error}</span><button aria-label="Dismiss error" onClick={() => setError('')}><X size={15} /></button></div>}
        {duplicateCandidate && <div className="duplicate-backdrop">
          <section
            ref={duplicateDialogRef}
            className="duplicate-dialog"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="duplicate-title"
            aria-describedby="duplicate-description"
            onKeyDown={(event) => {
              if (event.key === 'Escape' && !memoryBusy) {
                setDuplicateCandidate(null)
                return
              }
              if (event.key !== 'Tab') return
              const focusable = event.currentTarget.querySelectorAll<HTMLElement>('button:not([disabled])')
              const first = focusable[0]
              const last = focusable[focusable.length - 1]
              if (event.shiftKey && document.activeElement === first) {
                event.preventDefault()
                last?.focus()
              } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault()
                first?.focus()
              }
            }}
          >
            <div className="duplicate-heading">
              <div><span className="eyebrow">POSSIBLE DUPLICATE</span><h2 id="duplicate-title">Similar memory found</h2></div>
              <button className="icon-button" type="button" aria-label="Cancel duplicate handling" disabled={memoryBusy} onClick={() => setDuplicateCandidate(null)}><X size={17} /></button>
            </div>
            <p id="duplicate-description" className="duplicate-summary">{duplicateCandidate.message}</p>
            <p className="duplicate-explanation">{duplicateCandidate.explanation}</p>
            <div className="duplicate-comparison">
              <article><span>EXISTING MEMORY</span><p>{duplicateCandidate.memory.content}</p></article>
              <article><span>NEW MEMORY</span><p>{duplicateCandidate.submittedContent}</p></article>
            </div>
            <div className="duplicate-actions">
              {(duplicateCandidate.category === 'exact_duplicate' || duplicateCandidate.category === 'covered_by_existing') && <button className="primary-button" type="button" disabled={memoryBusy} onClick={() => void resolveDuplicate('keep')}>Keep Existing Memory</button>}
              {duplicateCandidate.category !== 'exact_duplicate' && duplicateCandidate.category !== 'covered_by_existing' && <button className="primary-button" type="button" disabled={memoryBusy} onClick={() => void resolveDuplicate('update')}>{memoryBusy ? 'Updating…' : 'Update Existing Memory'}</button>}
              <button className="secondary-button" type="button" disabled={memoryBusy} onClick={() => void resolveDuplicate('separate')}>{memoryBusy ? 'Saving…' : duplicateCandidate.category === 'potential_conflict' ? 'Keep Both Memories' : 'Save Separately'}</button>
              <button className="secondary-button" type="button" disabled={memoryBusy} onClick={() => setDuplicateCandidate(null)}>Cancel</button>
            </div>
          </section>
        </div>}

        {section === 'home' && <>
          <section className="welcome"><span className="eyebrow"><Sparkles size={13} /> YOUR PERSONAL MEMORY</span><h1>Your mind has enough<br className="desktop-break" /> to remember.</h1><p>Save anything worth remembering. Find it whenever you need it.</p></section>
          <section className="action-grid" aria-label="Primary actions">
            <button className="action-tile add-tile" onClick={startAddMemory}><span className="tile-icon"><Plus size={20} /></span><span className="tile-copy"><strong>Add Memory</strong><span>Have something you don’t want to forget? Save it here.</span></span><ArrowRight className="tile-arrow" size={18} /></button>
            <button className="action-tile search-tile" onClick={() => openSearch()}><span className="tile-icon"><Sparkles size={19} /></span><span className="tile-copy"><strong>Memory chat</strong><span>Ask naturally about something you saved.</span></span><ArrowRight className="tile-arrow" size={18} /></button>
          </section>
          <section className="recent-section"><div className="section-heading"><div><span className="eyebrow">YOUR COLLECTION</span><h2>Recently saved</h2></div><button className="text-link" onClick={() => navigateTo('memories')}>View all <ArrowRight size={14} /></button></div>
            {memoryBusy && memories.length === 0 ? <p className="muted-line">Loading memories…</p> : memories.length ? <div className="memory-list">{memories.slice(0, 4).map((memory) => <MemoryRow key={memory.id} memory={memory} isRevealed={revealedMemoryIds.has(memory.id)} onEdit={() => editMemory(memory)} onDelete={() => void deleteMemory(memory)} onReveal={() => void revealMemory(memory)} onHide={() => hideMemory(memory.id)} />)}</div> : <div className="empty-state"><span className="empty-icon"><Brain size={21} /></span><div><strong>You haven’t saved any memories yet.</strong><p>Start by adding something you want to remember.</p></div><button className="quiet-button" onClick={startAddMemory}><Plus size={15} /> Add memory</button></div>}
          </section>
        </>}

        {section === 'add' && <section className="page-section">
          <button className="back-link" onClick={() => { navigateTo(editing ? 'memories' : 'home'); setEditing(null) }}><ArrowLeft size={15} /> Back</button>
          <div className="page-intro"><span className="eyebrow">CAPTURE A THOUGHT</span><h1>{editing ? 'Edit memory' : 'Add memory'}</h1><p>Write anything you want Recallio to remember.</p></div>
          <form ref={memoryFormRef} className="memory-form" onSubmit={saveMemory}>
            <label htmlFor="memory-content">Your memory</label>
            <textarea
              ref={memoryTextareaRef}
              id="memory-content"
              rows={4}
              placeholder="Example: I kept my house documents in the bedroom cupboard, on the second shelf…"
              value={content}
              maxLength={10000}
              onChange={(event) => setContent(event.target.value)}
              onKeyDown={(event) => {
                if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && content.trim() && !memoryBusy) {
                  event.preventDefault()
                  memoryFormRef.current?.requestSubmit()
                }
              }}
              autoFocus
            />
            <label className="sensitive-toggle">
              <input type="checkbox" checked={isSensitive} onChange={(event) => setIsSensitive(event.target.checked)} />
              <span><strong>Protect this memory</strong><small>Its contents stay hidden in lists and search until you choose to reveal them.</small></span>
            </label>
            <div className="form-bottom"><span id="memory-count">{content.length.toLocaleString()} / 10,000</span><div><button type="button" className="secondary-button" onClick={() => { setContent(''); setEditing(null); setIsSensitive(false); navigateTo('home') }}>Cancel</button><button className="primary-button" disabled={!content.trim() || memoryBusy}>{memoryBusy ? 'Saving…' : editing ? 'Save changes' : 'Save memory'}<ArrowRight size={15} /></button></div></div>
          </form>
          <p className="privacy-note"><Check size={14} /> Only you can access your saved memories.</p>
        </section>}

        {section === 'search' && <section className="search-page">
          <div className="search-title-row">
            <div className="page-intro"><span className="eyebrow">MEMORY CHAT</span><h1>Chat with your memories</h1><p>Ask naturally, follow up, and get answers grounded in what you saved.</p></div>
            <button className="secondary-button" type="button" disabled={conversationBusy || searchBusy} onClick={() => void startNewConversation()}>
              <Plus size={14} /> {conversationBusy ? 'Starting…' : 'New conversation'}
            </button>
          </div>
          <div className="chat-composer-dock">
            <form className="search-form" onSubmit={searchBrain}>
              <Sparkles size={19} />
              <input aria-label="Message Recallio about your memories" placeholder="Ask about something you saved…" value={question} onChange={(event) => setQuestion(event.target.value)} />
              <button aria-label="Send message" disabled={!question.trim() || searchBusy}>{searchBusy ? <span className="spinner" /> : <ArrowRight size={18} />}</button>
            </form>
          </div>
          {searchTurns.length === 0 && !searchBusy && <div className="suggestions"><span>START WITH A QUESTION</span>{examples.map((example) => <button key={example} onClick={() => setQuestion(example)}>{example}<ArrowRight size={14} /></button>)}</div>}
          {searchTurns.map(({ question: asked, result: answer }, index) => (
            <section className="answer-panel chat-turn" key={`${index}-${asked}`} aria-label={`Answer to ${asked}`}>
              <div className="chat-user-message"><span>You</span><p>{asked}</p></div>
              <div className="chat-assistant-message">
                <div className="answer-heading"><div className="answer-label"><Sparkles size={15} /> RECALLIO</div><button className="copy-answer" type="button" onClick={() => void copyAnswer(answer.answer)}><Copy size={14} /> Copy answer</button></div>
                {answer.status !== 'not_found' && <p className="answer-state"><Check size={13} /> {answer.status === 'supported' ? 'Supported by saved memories' : searchStatusMessage(answer.status)}</p>}
                <div className="answer-text">{answer.answer}</div>
                {answer.sections?.length ? <div className="answer-sections">
                  {answer.sections.map((answerSection, sectionIndex) => <section className="answer-topic" key={`${answerSection.heading}-${sectionIndex}`}>
                    <h3>{answerSection.heading}</h3>
                    <p>{answerSection.text}</p>
                    {answerSection.sources.length > 0 && <SourceMemories memories={answerSection.sources} onOpen={editMemory} />}
                  </section>)}
                </div> : answer.sources.length > 0
                  ? <SourceMemories memories={answer.sources} onOpen={editMemory} />
                  : null}
                {answer.sensitive_memory_ids?.length ? <div className="protected-matches">
                  <strong>A protected memory may be relevant</strong>
                  <p>Its contents were not used to generate this answer.</p>
                  {answer.sensitive_memory_ids.map((memoryId) => revealedSearchMemories[memoryId]
                    ? <article className="revealed-memory" key={memoryId}>
                      <p>{revealedSearchMemories[memoryId].content}</p>
                      <button type="button" className="source-open" onClick={() => hideMemory(memoryId)}>Hide sensitive memory</button>
                    </article>
                    : <button className="quiet-button" type="button" key={memoryId} onClick={() => void revealMemory({
                      id: memoryId,
                      content: 'Sensitive memory',
                      created_at: '',
                      updated_at: '',
                      is_sensitive: true,
                      event_date: null,
                      event_time: null,
                      event_timezone: 'UTC',
                      event_description: null,
                      event_confirmed: false,
                    })}><Eye size={14} /> Reveal sensitive memory</button>)}
                </div> : null}
                {answer.status === 'not_found' && <div className="no-result"><p>Try asking another way, or save the missing detail so I can remember it.</p><button className="quiet-button" onClick={startAddMemory}><Plus size={15} /> Add memory</button></div>}
                {answer.answer_message_id && <div className="answer-feedback">
                  <span>{answer.feedback ? 'Thanks for your feedback.' : 'Was this answer helpful?'}</span>
                  <button type="button" aria-label="Mark answer helpful" aria-pressed={answer.feedback?.feedback_type === 'up'} disabled={feedbackBusy === answer.answer_message_id} onClick={() => void sendFeedback(answer.answer_message_id, 'up')}><ThumbsUp size={15} /></button>
                  <button type="button" aria-label="Mark answer not helpful" aria-pressed={answer.feedback?.feedback_type === 'down'} disabled={feedbackBusy === answer.answer_message_id} onClick={() => void sendFeedback(answer.answer_message_id, 'down')}><ThumbsDown size={15} /></button>
                  {feedbackBusy === answer.answer_message_id && <span className="sr-only">Saving feedback</span>}
                </div>}
              </div>
            </section>
          ))}
          {searchBusy && <div className="search-thinking"><span className="spinner" /> Recallio is thinking…</div>}
        </section>}

        {section === 'memories' && <section className="page-section">
          <div className="page-intro"><span className="eyebrow">YOUR COLLECTION</span><h1>All memories</h1><p>Everything you’ve chosen to remember, in one place.</p></div>
          <div className="memories-toolbar">
            <div className="filter-wrap"><Search size={16} /><input aria-label="Filter memories" placeholder="Filter memories…" value={filter} onChange={(event) => setFilter(event.target.value)} /><span>{hasMoreMemories ? `Showing ${shownMemories.length}+` : `${shownMemories.length} ${shownMemories.length === 1 ? 'memory' : 'memories'}`}</span></div>
            <button className={`secondary-button ${showDates ? 'active' : ''}`} type="button" onClick={() => { const next = !showDates; setShowDates(next); if (next) void loadDatedMemories() }}><CalendarDays size={14} /> {showDates ? 'Hide dates' : 'Dates'}</button>
          </div>
          {showDates && <section className="date-list" aria-label="Saved dates">
            <div className="subsection-heading"><h2>Dates in your memories</h2><span>Check or correct extracted dates.</span></div>
            {datesBusy && dateMemories.length === 0 ? <p className="muted-line">Loading dates…</p> : dateMemories.length
              ? dateMemories.map((memory) => <DateMemoryCard key={memory.id} memory={memory} busy={datesBusy} onSave={(memoryId, update) => void saveMemoryDate(memoryId, update)} />)
              : <p className="muted-line">No dates found in your saved memories yet.</p>}
          </section>}
          {memoryBusy && memories.length === 0 ? <p className="muted-line">Loading memories…</p> : shownMemories.length ? <div className="memory-list all-memory-list">{shownMemories.map((memory) => <MemoryRow key={memory.id} memory={memory} isRevealed={revealedMemoryIds.has(memory.id)} onEdit={() => editMemory(memory)} onDelete={() => void deleteMemory(memory)} onReveal={() => void revealMemory(memory)} onHide={() => hideMemory(memory.id)} />)}</div> : <div className="empty-state"><span className="empty-icon"><Brain size={21} /></span><div><strong>{memories.length ? 'No memories match that search.' : 'Your memory collection is empty.'}</strong><p>{memories.length ? 'Try a different word or phrase.' : 'Save a thought now and find it here later.'}</p></div>{!memories.length && <button className="quiet-button" onClick={startAddMemory}><Plus size={15} /> Add memory</button>}</div>}
          {hasMoreMemories && <button className="quiet-button load-more-button" type="button" disabled={memoryBusy} onClick={() => void loadMoreMemories()}>{memoryBusy ? 'Loading…' : 'Load more memories'}</button>}
        </section>}

        {section === 'settings' && <section className="page-section"><div className="page-intro"><span className="eyebrow">YOUR ACCOUNT</span><h1>Settings</h1><p>Manage your Recallio account.</p></div><div className="settings-block"><div><strong>Account</strong><span>Your sign-in email</span></div><p>{user.email}</p></div><div className="settings-block"><div><strong>Privacy</strong><span>Your memories are private to your account.</span></div><span className="privacy-badge"><Check size={14} /> Private</span></div><div className="settings-block"><div><strong>Sign out</strong><span>Sign out of Recallio on this device.</span></div><button className="secondary-button" onClick={() => void signOut()}><LogOut size={15} /> Sign out</button></div><div className="settings-block"><div><strong>Delete account</strong><span>Permanently delete your account and all its memories.</span></div><button className="secondary-button danger-button" onClick={() => void deleteAccount()}><Trash2 size={15} /> Delete account</button></div></section>}
        <footer className="page-footer"><span>Recallio</span><span>Your second brain. Always within reach.</span></footer>
      </div>
    </main>
  </div>
}
