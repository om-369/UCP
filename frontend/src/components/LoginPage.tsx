/**
 * Welcome screen shown until the user has a valid token: sign in, or create an
 * account. The left panel introduces the assistant; the right holds the form.
 */

import { useMemo, useState, type FormEvent, type ReactNode } from 'react'

import { AgentError } from '../lib/api'
import { BrandLogo } from './BrandLogo'
import { useAuth } from '../state/AuthContext'
import { IconBag, IconEye, IconEyeOff, IconLock, IconShield, IconSparkle, IconTruck } from './icons'
import { ThemeToggle } from './ThemeToggle'

type Mode = 'signin' | 'signup'

const USERNAME_RE = /^[A-Za-z0-9._-]{3,32}$/
/** The backend refuses longer values (client.py), so say so before sending. */
const MAX_NAME_LENGTH = 100
const MAX_PASSWORD_LENGTH = 1024
/** name@domain.tld with no spaces; plain checks, no regex backtracking (matches the backend). */
function looksLikeEmail(value: string): boolean {
  if (value.length > 254 || /\s/.test(value) || value.split('@').length !== 2) return false
  const [local, domain] = value.split('@')
  return local.length > 0 && domain.includes('.') && !domain.startsWith('.') && !domain.endsWith('.')
}

/** 0-4: length, mixed case, a digit, a symbol. */
function strength(password: string): number {
  if (!password) return 0
  let score = password.length >= 8 ? 1 : 0
  if (/[a-z]/.test(password) && /[A-Z]/.test(password)) score++
  if (/\d/.test(password)) score++
  if (/[^A-Za-z0-9]/.test(password)) score++
  return Math.max(1, score)
}

const STRENGTH = ['', 'Weak', 'Fair', 'Good', 'Strong']

const PERKS = [
  { icon: <IconSparkle size={16} />, title: 'Ask, don’t browse', body: 'Describe what you need and get matched products from every partner store.' },
  { icon: <IconBag size={16} />, title: 'One cart, many stores', body: 'Collect items across stores and check out each one in a couple of clicks.' },
  { icon: <IconTruck size={16} />, title: 'Saved delivery details', body: 'Your address and contact details pre-fill every checkout.' },
]

function PasswordInput({
  value,
  onChange,
  autoComplete,
  disabled,
  placeholder,
}: {
  value: string
  onChange: (value: string) => void
  autoComplete: string
  disabled: boolean
  placeholder?: string
}) {
  const [shown, setShown] = useState(false)
  return (
    <div className="auth-input-wrap">
      <input
        type={shown ? 'text' : 'password'}
        autoComplete={autoComplete}
        value={value}
        placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        required
      />
      <button
        type="button"
        className="auth-reveal"
        onClick={() => setShown(!shown)}
        aria-label={shown ? 'Hide password' : 'Show password'}
        tabIndex={-1}
      >
        {shown ? <IconEyeOff size={15} /> : <IconEye size={15} />}
      </button>
    </div>
  )
}

function SignInForm({ onSwitch }: { onSwitch: () => void }) {
  const { login } = useAuth()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await login(username.trim(), password)
    } catch (err) {
      setError(err instanceof AgentError ? err.message : 'Sign in failed.')
      setBusy(false)
    }
  }

  return (
    <form className="auth-form" onSubmit={submit} noValidate>
      <header>
        <h2>Welcome back</h2>
        <p>Sign in to pick up where you left off.</p>
      </header>

      <label className="auth-field">
        <span>Username</span>
        <input
          autoComplete="username"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          disabled={busy}
          required
        />
      </label>
      <label className="auth-field">
        <span>Password</span>
        <PasswordInput value={password} onChange={setPassword} autoComplete="current-password" disabled={busy} />
      </label>

      {error && (
        <p className="login-error" role="alert">
          {error}
        </p>
      )}

      <button type="submit" className="btn btn-primary auth-submit" disabled={busy || !username || !password}>
        {busy ? 'Signing in…' : 'Sign in'}
      </button>

      <p className="auth-switch">
        New here?{' '}
        <button type="button" onClick={onSwitch}>
          Create an account
        </button>
      </p>
    </form>
  )
}

function SignUpForm({ onSwitch }: { onSwitch: () => void }) {
  const { signup } = useAuth()
  const [form, setForm] = useState({ first_name: '', last_name: '', email: '', username: '', password: '', confirm: '' })
  const [agreed, setAgreed] = useState(false)
  const [touched, setTouched] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const set = (name: keyof typeof form) => (value: string) => setForm((current) => ({ ...current, [name]: value }))
  const score = strength(form.password)

  const problems = useMemo(() => {
    const found: Partial<Record<keyof typeof form | 'agreed', string>> = {}
    if (!form.first_name.trim()) found.first_name = 'Enter your first name'
    else if (form.first_name.trim().length > MAX_NAME_LENGTH) found.first_name = `At most ${MAX_NAME_LENGTH} characters`
    if (form.last_name.trim().length > MAX_NAME_LENGTH) found.last_name = `At most ${MAX_NAME_LENGTH} characters`
    if (!looksLikeEmail(form.email.trim())) found.email = 'Enter a valid email address'
    if (!USERNAME_RE.test(form.username.trim())) found.username = '3–32 letters, numbers, dots, dashes or underscores'
    if (form.password.length < 8) found.password = 'At least 8 characters'
    else if (form.password.length > MAX_PASSWORD_LENGTH) found.password = `At most ${MAX_PASSWORD_LENGTH} characters`
    if (form.confirm !== form.password) found.confirm = 'Passwords don’t match'
    if (!agreed) found.agreed = 'Accept the terms to continue'
    return found
  }, [form, agreed])

  const show = (name: keyof typeof problems) => (touched ? problems[name] : undefined)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setTouched(true)
    if (Object.keys(problems).length > 0) return
    setBusy(true)
    setError(null)
    try {
      await signup({
        username: form.username.trim(),
        password: form.password,
        first_name: form.first_name.trim(),
        last_name: form.last_name.trim(),
        email: form.email.trim(),
      })
    } catch (err) {
      setError(err instanceof AgentError ? err.message : 'Could not create the account.')
      setBusy(false)
    }
  }

  const field = (name: keyof typeof form, label: string, input: ReactNode, wide = false) => (
    <label className={`auth-field${wide ? ' wide' : ''}${show(name) ? ' invalid' : ''}`}>
      <span>{label}</span>
      {input}
      {show(name) && <em>{show(name)}</em>}
    </label>
  )

  return (
    <form className="auth-form" onSubmit={submit} noValidate>
      <header>
        <h2>Create your account</h2>
        <p>It takes less than a minute. Your details pre-fill every checkout.</p>
      </header>

      <div className="auth-grid">
        {field(
          'first_name',
          'First name',
          <input autoComplete="given-name" value={form.first_name} onChange={(e) => set('first_name')(e.target.value)} disabled={busy} />,
        )}
        {field(
          'last_name',
          'Last name',
          <input autoComplete="family-name" value={form.last_name} onChange={(e) => set('last_name')(e.target.value)} disabled={busy} />,
        )}
        {field(
          'email',
          'Email',
          <input type="email" autoComplete="email" placeholder="name@example.com" value={form.email} onChange={(e) => set('email')(e.target.value)} disabled={busy} />,
          true,
        )}
        {field(
          'username',
          'Username',
          <input autoComplete="username" value={form.username} onChange={(e) => set('username')(e.target.value)} disabled={busy} />,
          true,
        )}
        {field(
          'password',
          'Password',
          <>
            <PasswordInput value={form.password} onChange={set('password')} autoComplete="new-password" disabled={busy} placeholder="At least 8 characters" />
            {form.password && (
              <span className={`auth-strength s${score}`} aria-live="polite">
                <span className="auth-strength-bar">
                  <i />
                  <i />
                  <i />
                  <i />
                </span>
                {STRENGTH[score]}
              </span>
            )}
          </>,
          true,
        )}
        {field(
          'confirm',
          'Confirm password',
          <PasswordInput value={form.confirm} onChange={set('confirm')} autoComplete="new-password" disabled={busy} />,
          true,
        )}
      </div>

      <label className={`auth-check${show('agreed') ? ' invalid' : ''}`}>
        <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} disabled={busy} />
        <span>I agree to the Terms of Service and Privacy Policy.</span>
      </label>

      {error && (
        <p className="login-error" role="alert">
          {error}
        </p>
      )}

      <button type="submit" className="btn btn-primary auth-submit" disabled={busy}>
        {busy ? 'Creating account…' : 'Create account'}
      </button>

      <p className="auth-switch">
        Already have an account?{' '}
        <button type="button" onClick={onSwitch}>
          Sign in
        </button>
      </p>
    </form>
  )
}

export function LoginPage() {
  const [mode, setMode] = useState<Mode>('signin')

  return (
    <div className="auth-shell">
      <aside className="auth-hero">
        <div className="brand">
          <BrandLogo className="brand-mark" />
          <div className="brand-text">
            <strong>Shopping Assistant</strong>
            <span>Powered by UCP</span>
          </div>
        </div>

        <div className="auth-hero-copy">
          <h1>
            From intent to purchase, <em>in seconds.</em>
          </h1>
          <ul className="auth-perks">
            {PERKS.map((perk) => (
              <li key={perk.title}>
                <span className="auth-perk-icon">{perk.icon}</span>
                <span>
                  <strong>{perk.title}</strong>
                  <span>{perk.body}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>

        <p className="auth-hero-foot">
          <IconShield size={14} /> Payments are completed securely on each store’s own checkout.
        </p>
      </aside>

      <main className="auth-panel">
        <div className="auth-top">
          <div className="auth-tabs" role="tablist" aria-label="Account">
            <button type="button" role="tab" aria-selected={mode === 'signin'} className={mode === 'signin' ? 'active' : ''} onClick={() => setMode('signin')}>
              Sign in
            </button>
            <button type="button" role="tab" aria-selected={mode === 'signup'} className={mode === 'signup' ? 'active' : ''} onClick={() => setMode('signup')}>
              Sign up
            </button>
            <span className={`auth-tabs-thumb ${mode}`} aria-hidden="true" />
          </div>
          <ThemeToggle />
        </div>

        <div className="auth-card" key={mode}>
          {mode === 'signin' ? (
            <SignInForm onSwitch={() => setMode('signup')} />
          ) : (
            <SignUpForm onSwitch={() => setMode('signin')} />
          )}
        </div>

        <p className="auth-legal">
          <IconLock size={12} /> Your password is stored as a salted hash and never shared with stores.
        </p>
      </main>
    </div>
  )
}
