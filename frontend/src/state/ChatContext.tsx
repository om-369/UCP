/**
 * Conversation state.
 *
 * `send` is the single way anything enters the conversation. Buttons inside
 * product, cart and checkout cards call it too, so clicking "Add to cart" is
 * recorded as a user turn exactly as if it had been typed — the transcript
 * stays a complete record of the session.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'

import { AgentError, api } from '../lib/api'
import { MAX_COMPARE_ITEMS, productCompareKey } from '../lib/product'
import type { ChatReply, ChatState, CheckoutDetails, CompareSelection, Message, PaymentStatus, ProductCard } from '../lib/types'

/** While the shopper is on a store's payment page: what we are waiting for. */
export type AwaitingPayment = {
  store: string
  url: string
  startedAt: number
  /** The latest answer from the store, once one has been asked for. */
  last?: PaymentStatus['status']
  checking: boolean
  checkedAt?: number
}

/**
 * How often the store is asked while the shopper is paying: often at first (most
 * payments finish within a couple of minutes), then less and less, and never while
 * this tab is hidden: coming back to the tab always asks at once. After POLL_FOR_MS
 * only the "I've paid" button and returning to the tab ask.
 */
const POLL_FOR_MS = 20 * 60_000
function pollDelay(elapsedMs: number): number {
  if (elapsedMs < 2 * 60_000) return 10_000
  if (elapsedMs < 6 * 60_000) return 20_000
  return 45_000
}

const WELCOME: Message = {
  id: 'welcome',
  role: 'assistant',
  blocks: [
    {
      type: 'text',
      text:
        'Welcome. I can help you find products across our partner stores, ' +
        'compare options and prepare your checkout. What are you looking for today?',
    },
  ],
}

const OPENING_SUGGESTIONS = [
  'A sofa for my living room',
  'Allbirds slip-ons',
  'Car cleaning products',
  'Which stores can you shop at?',
]

type ChatContextValue = {
  messages: Message[]
  suggestions: string[]
  state: ChatState
  sending: boolean
  send: (text: string, image?: Blob) => void
  submitCheckoutDetails: (details: CheckoutDetails, saveToProfile?: boolean) => void
  startCheckout: (storeId: string, storeName: string) => void
  /** Cancel the open checkout at the store (and stop waiting for its payment). */
  cancelCheckout: () => void
  /** Pay now and place the order, for a store with no payment page of its own. */
  completeOrder: () => void
  /** Whether completeOrder's request is in flight. */
  placingOrder: boolean
  newChat: () => void
  /** The session id, for calls made outside the transcript (the cart popup). */
  getSessionId: () => string | null
  /** Apply a reply from outside the transcript: keeps the session and cart badge current. */
  applyReply: (reply: ChatReply) => void
  cartOpen: boolean
  setCartOpen: (open: boolean) => void
  awaitingPayment: AwaitingPayment | null
  /** The shopper opened a store's payment page: start watching the checkout. */
  beginPayment: (store: string, url: string) => void
  /** Ask the store now (the "I've paid" button). */
  checkPayment: () => void
  /** Stop watching without changing the checkout. */
  dismissPayment: () => void
  compareItems: CompareSelection[]
  compareOpen: boolean
  setCompareOpen: (open: boolean) => void
  isCompared: (product: ProductCard) => boolean
  canCompare: (product: ProductCard) => boolean
  toggleCompare: (product: ProductCard, variantId?: string) => void
  updateCompareVariant: (product: ProductCard, variantId?: string) => void
  removeCompared: (product: ProductCard) => void
  clearCompare: () => void
}

const ChatContext = createContext<ChatContextValue | null>(null)

const EMPTY_STATE: ChatState = {
  cart_count: 0,
  cart_subtotal: 0,
  checkout_id: null,
  order_id: null,
}

export function ChatProvider({ children }: { children: ReactNode }) {
  const [messages, setMessages] = useState<Message[]>([WELCOME])
  const [suggestions, setSuggestions] = useState<string[]>(OPENING_SUGGESTIONS)
  const [state, setState] = useState<ChatState>(EMPTY_STATE)
  const [sending, setSending] = useState(false)
  const [cartOpen, setCartOpen] = useState(false)
  const [awaitingPayment, setAwaitingPayment] = useState<AwaitingPayment | null>(null)
  const [placingOrder, setPlacingOrder] = useState(false)
  const [compareItems, setCompareItems] = useState<CompareSelection[]>([])
  const [compareOpen, setCompareOpen] = useState(false)

  const sessionId = useRef<string | null>(null)
  const counter = useRef(0)
  const inFlight = useRef(false)
  /** Object URLs of images shown in the shopper's bubbles; released when the chat is cleared. */
  const imageUrls = useRef<string[]>([])

  const releaseImages = useCallback(() => {
    imageUrls.current.forEach((url) => URL.revokeObjectURL(url))
    imageUrls.current = []
  }, [])

  // Signing out unmounts the chat: release its images then too.
  useEffect(() => releaseImages, [releaseImages])

  /** One turn: show `text` as the shopper's message, then the reply from `request`. */
  const runTurn = useCallback((text: string, request: () => Promise<ChatReply>, image?: Blob) => {
    // One turn at a time: the agent's session state is not reentrant, and
    // overlapping turns would interleave cart mutations.
    if (inFlight.current) return

    inFlight.current = true
    setSending(true)
    setSuggestions([])

    const turn = ++counter.current
    const pendingId = `a${turn}`
    const imageUrl = image ? URL.createObjectURL(image) : undefined
    if (imageUrl) imageUrls.current.push(imageUrl)
    setMessages((current) => [
      ...current,
      { id: `u${turn}`, role: 'user', text, image: imageUrl },
      { id: pendingId, role: 'assistant', pending: true },
    ])

    void (async () => {
      try {
        const reply = await request()
        sessionId.current = reply.session_id
        setMessages((current) =>
          current.map((message) =>
            message.id === pendingId
              ? { id: pendingId, role: 'assistant', blocks: reply.blocks }
              : message,
          ),
        )
        setSuggestions(reply.suggestions)
        setState(reply.state)
      } catch (error) {
        const text =
          error instanceof AgentError
            ? error.message
            : 'Something went wrong talking to the agent.'
        setMessages((current) =>
          current.map((message) =>
            message.id === pendingId
              ? {
                  id: pendingId,
                  role: 'assistant',
                  failed: true,
                  blocks: [{ type: 'notice', tone: 'error', text }],
                }
              : message,
          ),
        )
        setSuggestions(['Try again'])
      } finally {
        inFlight.current = false
        setSending(false)
      }
    })()
  }, [])

  const send = useCallback(
    (raw: string, image?: Blob) => {
      // An image with no words still needs a message for the agent to act on.
      const text = raw.trim() || (image ? 'Find products like this image' : '')
      if (!text) return
      // Text-only turns call the API exactly as before; only a turn with an image passes it on.
      runTurn(text, () => (image ? api.chat(text, sessionId.current, image) : api.chat(text, sessionId.current)), image)
    },
    [runTurn],
  )

  const submitCheckoutDetails = useCallback(
    (details: CheckoutDetails, saveToProfile = false) => {
      const sid = sessionId.current
      if (sid) runTurn('Delivery details', () => api.checkoutDetails(sid, details, saveToProfile))
    },
    [runTurn],
  )

  const startCheckout = useCallback(
    (storeId: string, storeName: string) => {
      const sid = sessionId.current
      if (sid) runTurn(`Checkout ${storeName}`, () => api.startCheckout(sid, storeId))
    },
    [runTurn],
  )

  const cancelCheckout = useCallback(() => {
    const sid = sessionId.current
    if (!sid) return
    setAwaitingPayment(null)
    runTurn('Cancel checkout', () => api.cancelCheckout(sid))
  }, [runTurn])

  const isCompared = useCallback(
    (product: ProductCard) => {
      const key = productCompareKey(product)
      return key !== null && compareItems.some((item) => productCompareKey(item.product) === key)
    },
    [compareItems],
  )

  const canCompare = useCallback(
    (product: ProductCard) => isCompared(product) || (productCompareKey(product) !== null && compareItems.length < MAX_COMPARE_ITEMS),
    [compareItems.length, isCompared],
  )

  const removeCompared = useCallback((product: ProductCard) => {
    const key = productCompareKey(product)
    if (key === null) return
    const remaining = compareItems.filter((item) => productCompareKey(item.product) !== key)
    setCompareItems(remaining)
    if (remaining.length === 0) setCompareOpen(false)
  }, [compareItems])

  const toggleCompare = useCallback(
    (product: ProductCard, variantId?: string) => {
      if (isCompared(product)) {
        removeCompared(product)
        return
      }
      if (!canCompare(product)) return
      setCompareItems([...compareItems, { product, variant_id: variantId }])
    },
    [canCompare, compareItems, isCompared, removeCompared],
  )

  const updateCompareVariant = useCallback((product: ProductCard, variantId?: string) => {
    const key = productCompareKey(product)
    if (key === null) return
    setCompareItems((current) =>
      current.map((item) =>
        productCompareKey(item.product) === key ? { ...item, variant_id: variantId } : item,
      ),
    )
  }, [])

  const clearCompare = useCallback(() => {
    setCompareItems([])
    setCompareOpen(false)
  }, [])

  /**
   * The checkout card's Place the order button: pays with the store's own mock payment
   * handler (no hand-off page). Reports the outcome the same way checkPayment does, as a
   * payment card in the transcript, so a store with no continue_url ends up at the same
   * "order placed" result as a store the shopper pays on its own page.
   */
  const completeOrder = useCallback(() => {
    const sid = sessionId.current
    if (!sid || placingOrder || inFlight.current) return
    setPlacingOrder(true)

    void (async () => {
      try {
        const reply = await api.completeCheckout(sid)
        const { payment } = reply
        setState(reply.state)
        const turn = ++counter.current
        setMessages((current) => [
          ...current,
          { id: `p${turn}`, role: 'assistant', blocks: [{ type: 'payment', payment }, ...reply.blocks] },
        ])
        setSuggestions(
          payment.status === 'completed'
            ? ['Find something else', "What's in my cart?"]
            : ["What's in my cart?", 'Checkout again'],
        )
      } catch (error) {
        const text = error instanceof AgentError ? error.message : 'Something went wrong placing the order.'
        const turn = ++counter.current
        setMessages((current) => [
          ...current,
          { id: `e${turn}`, role: 'assistant', blocks: [{ type: 'notice', tone: 'error', text }] },
        ])
      } finally {
        setPlacingOrder(false)
      }
    })()
  }, [placingOrder])

  const newChat = useCallback(() => {
    sessionId.current = null
    counter.current = 0
    releaseImages()
    setMessages([WELCOME])
    setSuggestions(OPENING_SUGGESTIONS)
    setState(EMPTY_STATE)
    setAwaitingPayment(null)
    clearCompare()
  }, [clearCompare, releaseImages])

  const getSessionId = useCallback(() => sessionId.current, [])

  const applyReply = useCallback((reply: ChatReply) => {
    sessionId.current = reply.session_id
    setState(reply.state)
  }, [])

  // ------------------------------------------------------------ payment hand-off

  const checkingPayment = useRef(false)

  const beginPayment = useCallback((store: string, url: string) => {
    setAwaitingPayment({ store, url, startedAt: Date.now(), checking: false })
  }, [])

  const dismissPayment = useCallback(() => setAwaitingPayment(null), [])

  /** Ask the store how the checkout stands; a final answer is added to the transcript. */
  const checkPayment = useCallback(() => {
    const sid = sessionId.current
    // Never alongside a chat turn: both touch the same session on the server.
    if (!sid || checkingPayment.current || inFlight.current) return
    checkingPayment.current = true
    setAwaitingPayment((current) => (current ? { ...current, checking: true } : current))

    void (async () => {
      try {
        const reply = await api.checkoutStatus(sid)
        const { payment } = reply
        const final = ['completed', 'canceled', 'expired', 'none'].includes(payment.status)
        if (!final) {
          setAwaitingPayment((current) =>
            current ? { ...current, checking: false, last: payment.status, checkedAt: Date.now() } : current,
          )
          return
        }
        setAwaitingPayment(null)
        setState(reply.state)
        if (payment.status === 'none') return
        // The outcome joins the conversation, so the shopper (and the agent, through its
        // history on the server) knows the payment went through or did not.
        const turn = ++counter.current
        setMessages((current) => [
          ...current,
          { id: `p${turn}`, role: 'assistant', blocks: [{ type: 'payment', payment }, ...reply.blocks] },
        ])
        setSuggestions(
          payment.status === 'completed'
            ? ['Find something else', "What's in my cart?"]
            : ["What's in my cart?", 'Checkout again'],
        )
      } catch {
        setAwaitingPayment((current) =>
          current ? { ...current, checking: false, last: 'unknown', checkedAt: Date.now() } : current,
        )
      } finally {
        checkingPayment.current = false
      }
    })()
  }, [])

  // Watch the checkout while the shopper is away: on a timer, and right away when they
  // come back to this tab (the usual moment a payment has just finished).
  const watching = awaitingPayment !== null
  const startedAt = awaitingPayment?.startedAt
  useEffect(() => {
    if (!watching || startedAt === undefined) return
    let timer: number | undefined
    const schedule = () => {
      const elapsed = Date.now() - startedAt
      if (elapsed >= POLL_FOR_MS) return
      timer = window.setTimeout(() => {
        if (document.visibilityState === 'visible') checkPayment()
        schedule()
      }, pollDelay(elapsed))
    }
    schedule()
    // Focus and visibilitychange often fire together; the backend answers both from one store call.
    const onVisible = () => {
      if (document.visibilityState === 'visible') checkPayment()
    }
    window.addEventListener('focus', onVisible)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('focus', onVisible)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [watching, startedAt, checkPayment])

  const value = useMemo(
    () => ({
      messages,
      suggestions,
      state,
      sending,
      send,
      submitCheckoutDetails,
      startCheckout,
      cancelCheckout,
      completeOrder,
      placingOrder,
      newChat,
      getSessionId,
      applyReply,
      cartOpen,
      setCartOpen,
      awaitingPayment,
      beginPayment,
      checkPayment,
      dismissPayment,
      compareItems,
      compareOpen,
      setCompareOpen,
      isCompared,
      canCompare,
      toggleCompare,
      updateCompareVariant,
      removeCompared,
      clearCompare,
    }),
    [
      messages,
      suggestions,
      state,
      sending,
      send,
      submitCheckoutDetails,
      startCheckout,
      cancelCheckout,
      completeOrder,
      placingOrder,
      newChat,
      getSessionId,
      applyReply,
      cartOpen,
      awaitingPayment,
      beginPayment,
      checkPayment,
      dismissPayment,
      compareItems,
      compareOpen,
      isCompared,
      canCompare,
      toggleCompare,
      updateCompareVariant,
      removeCompared,
      clearCompare,
    ],
  )

  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>
}

export function useChat(): ChatContextValue {
  const context = useContext(ChatContext)
  if (!context) throw new Error('useChat must be used inside <ChatProvider>')
  return context
}
