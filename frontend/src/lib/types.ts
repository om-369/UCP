/**
 * Wire types for the chat API.
 *
 * The agent answers each turn with a list of *blocks*. A block is one thing to
 * render inline in the conversation: a paragraph, a product carousel, the
 * cart, the live checkout, or the finished order.
 */

export type Money = { amount: number; currency: string }

export type Rating = {
  value: number
  scale_min?: number
  scale_max: number
  count?: number
}

export type CardVariant = {
  id: string
  label?: string
  price: Money
  list_price?: Money
  available: boolean
  status?: string
  stock?: number | null
}

export type ProductCard = {
  id: string
  merchant_id: string
  merchant_name: string
  handle?: string
  title: string
  brand?: string
  tagline?: string
  category?: string
  image?: string
  /** Price of the featured variant, which follows any size the shopper asked for. */
  price: Money
  list_price?: Money
  price_from?: Money
  rating?: Rating
  availability?: string
  variant_count: number
  variant_label?: string
  /** Units on hand. Null for variants the merchant does not stock-track. */
  stock?: number | null
  /** Every variant, so the card can offer size chips without a round trip. */
  variants?: CardVariant[]
  option_name?: string
}

export type CompareSelection = {
  product: ProductCard
  variant_id?: string
}

/** One of several things asked for at once, shown in its own column. */
export type ProductGroup = {
  title: string
  stores: string[]
  products: ProductCard[]
}

export type ProductOptionValue = {
  id?: string
  label: string
  available: boolean
  price?: Money
}

export type ProductDetail = ProductCard & {
  description?: string
  highlights: string[]
  tags: string[]
  option_name?: string
  options: ProductOptionValue[]
  variant: {
    id: string
    sku?: string
    label?: string
    price: Money
    list_price?: Money
    availability?: string
    purchasable: boolean
    stock?: number | null
    backorderable?: boolean
  }
  policies: { label: string; text?: string }[]
}

export type CartLine = {
  variant_id: string
  title: string
  variant_label?: string
  image?: string
  price: number
  quantity: number
  line_total: number
  availability?: string
}

export type Total = { type: string; display_text?: string; amount: number }

export type UcpMessage = {
  type: 'error' | 'warning' | 'info'
  code?: string
  content: string
  /** JSONPath of the field the message is about, e.g. "$.buyer.phone_number". */
  path?: string | null
  severity?: string | null
}

export type CheckoutView = {
  id: string
  status: string
  currency: string
  line_items: {
    id: string
    title: string
    variant_label?: string
    image?: string
    price: number
    quantity: number
    line_total: number
  }[]
  totals: Total[]
  buyer?: {
    first_name?: string
    last_name?: string
    email?: string
    phone_number?: string
  }
  address: Record<string, string>
  shipping_options: {
    id: string
    title: string
    description?: string
    carrier?: string
    amount: number
  }[]
  selected_shipping_id?: string
  instruments: { id: string; label: string; handler: string; selected: boolean }[]
  messages: UcpMessage[]
  links: { type: string; url: string; title?: string }[]
  /** Details the shopper entered, to pre-fill the delivery details form. */
  details: CheckoutDetails
  /**
   * The store's own checkout page (UCP continue_url), where payment and placing the order
   * happen. Set by the backend once nothing fixable is left, for every store. Always https.
   */
  continue_url?: string | null
  /** The store's name, e.g. "Pier 1". */
  store?: string
}

/** The checkout card's delivery details form. Country is a two-letter ISO code. */
export type CheckoutDetails = {
  email: string
  first_name: string
  last_name: string
  phone: string
  street_address: string
  city: string
  region: string
  postal_code: string
  country: string
}

/** The persisted buyer profile (GET/PATCH /api/profile). Empty fields are null. */
export type BuyerProfile = {
  first_name: string | null
  last_name: string | null
  email: string | null
  phone: string | null
}

/** The persisted default shipping address. Empty fields are null. */
export type AddressProfile = {
  street_address: string | null
  city: string | null
  region: string | null
  postal_code: string | null
  country: string | null
}

/** Market and language preferences, sent to stores as UCP `context` hints. */
export type MarketPreferences = {
  country: string | null
  preferred_currency: string | null
  language: string | null
  region: string | null
  postal_code: string | null
}

export type DetectedLocation = {
  city: string
  country: string
  preferred_currency: string
  language: string
  region: string
  postal_code: string
}

export type Profile = {
  id: number
  schema_version: number
  buyer: BuyerProfile
  market: MarketPreferences
  /** Missing on backends without the saved-address feature. */
  address?: AddressProfile
  updated_at: string
}

/** Only the keys present are changed; an explicit null clears a field. */
export type ProfilePatch = {
  buyer?: Partial<BuyerProfile>
  market?: Partial<MarketPreferences>
  address?: Partial<AddressProfile>
}

export type OrderView = {
  id: string
  label?: string
  currency: string
  permalink_url: string
  line_items: {
    id: string
    title: string
    image?: string
    quantity: number
    line_total: number
    status: string
  }[]
  totals: Total[]
  destination: Record<string, string>
  method?: string
  expected_on?: string
  events: {
    id: string
    occurred_at: string
    type: string
    description?: string
    carrier?: string
    tracking_number?: string
    tracking_url?: string
  }[]
}

export type Block =
  | { type: 'text'; text: string }
  | { type: 'notice'; tone: 'error' | 'warning' | 'info'; text: string }
  | { type: 'products'; products: ProductCard[]; groups?: ProductGroup[] }
  | { type: 'product'; product: ProductDetail }
  | {
      type: 'cart'
      store?: string | null
      store_id?: string | null
      currency: string
      subtotal: number
      lines: CartLine[]
    }
  | { type: 'checkout'; checkout: CheckoutView }
  | { type: 'order'; order: OrderView }
  | { type: 'stores'; stores: StoreCard[] }
  | PaymentBlock

export type ChatState = {
  cart_count: number
  cart_subtotal: number
  checkout_id: string | null
  order_id: string | null
}

export type ChatReply = {
  session_id: string
  blocks: Block[]
  suggestions: string[]
  state: ChatState
}

/**
 * Where the checkout stands after the shopper went to the store's payment page
 * (POST /api/checkout/status). UCP has no "payment failed" status: a declined
 * payment leaves the checkout open, which reads as `pending` here.
 */
export type PaymentStatus = {
  status: 'none' | 'pending' | 'processing' | 'completed' | 'canceled' | 'expired' | 'unknown'
  store?: string
  store_id?: string
  currency?: string
  total?: number
  order_id?: string | null
  order_url?: string | null
}

export type CheckoutStatusReply = ChatReply & { payment: PaymentStatus }

/** An order the store confirmed in this session, kept for the cart popup. */
export type PlacedOrder = {
  store: string
  order_id?: string | null
  order_url?: string | null
  currency: string
  total: number
  line_items: CheckoutView['line_items']
  address: Record<string, string>
  delivery?: string | null
}

/** POST /api/cart: the carts, plus the open checkout as the store has it and the orders placed. */
export type CartReply = ChatReply & {
  checkout: (CheckoutView & { store_id: string }) | null
  orders: PlacedOrder[]
}

/** A block the frontend adds itself, never sent by the agent: the result of a store payment. */
export type PaymentBlock = { type: 'payment'; payment: PaymentStatus }

export type Message = {
  id: string
  role: 'user' | 'assistant'
  /** User turns carry plain text (and an optional image data URL); assistant turns carry blocks. */
  text?: string
  image?: string
  blocks?: Block[]
  pending?: boolean
  failed?: boolean
}

export type Health = {
  agent: { status: string; version: string; profile_url: string; merchant_url: string }
  merchant: {
    reachable: boolean
    status: number
    latency_ms: number
    name?: string | null
  }
  stores?: StoreStatus[]
}

/** One store in the "which stores can you shop at" answer. */
export type StoreCard = {
  id: string
  name: string
  url: string
  logo: string | null
  categories: string[]
  available: boolean
}

/** One store in the sidebar list. `category` is the main thing it sells. */
export type StoreStatus = {
  id: string
  name: string
  url: string
  logo: string | null
  category: string | null
  online: boolean
}
