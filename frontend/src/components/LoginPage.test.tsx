import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { AgentError, api } from '../test/mockApi'
import { AuthProvider } from '../state/AuthContext'
import { LoginPage } from './LoginPage'

vi.mock('../lib/api', () => import('../test/mockApi'))

function renderPage() {
  return render(
    <AuthProvider>
      <LoginPage />
    </AuthProvider>,
  )
}

beforeEach(() => vi.resetAllMocks())

describe('sign in', () => {
  it('signs in with the trimmed username', async () => {
    const user = userEvent.setup()
    renderPage()
    expect(screen.getByRole('heading', { name: 'From intent to purchase, in seconds.' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('Username'), '  harry  ')
    await user.type(screen.getByLabelText('Password'), 'secret-pass')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(api.login).toHaveBeenCalledWith('harry', 'secret-pass')
  })

  it('shows the reason a sign-in failed', async () => {
    api.login.mockRejectedValueOnce(new AgentError('Wrong username or password'))
    const user = userEvent.setup()
    renderPage()
    await user.type(screen.getByLabelText('Username'), 'harry')
    await user.type(screen.getByLabelText('Password'), 'nope')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Wrong username or password')
  })

  it('shows the server’s wait message after too many failed attempts', async () => {
    api.login.mockRejectedValueOnce(new AgentError('Too many failed sign-in attempts. Try again in 15 minutes.'))
    const user = userEvent.setup()
    renderPage()
    await user.type(screen.getByLabelText('Username'), 'harry')
    await user.type(screen.getByLabelText('Password'), 'nope')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Try again in 15 minutes.')
    // The form is usable again, so the user can retry once the wait is over.
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeEnabled()
  })

  it('shows a generic message for an unexpected failure and can reveal the password', async () => {
    api.login.mockRejectedValueOnce(new Error('boom'))
    const user = userEvent.setup()
    renderPage()
    const password = screen.getByLabelText('Password')
    await user.type(screen.getByLabelText('Username'), 'harry')
    await user.type(password, 'pw')
    await user.click(screen.getByRole('button', { name: 'Show password' }))
    expect(password).toHaveAttribute('type', 'text')
    await user.click(screen.getByRole('button', { name: 'Hide password' }))
    expect(password).toHaveAttribute('type', 'password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Sign in failed.')
  })
})

describe('sign up', () => {
  async function openSignUp() {
    const user = userEvent.setup()
    renderPage()
    await user.click(screen.getByRole('tab', { name: 'Sign up' }))
    return user
  }

  it('lists every problem before sending anything', async () => {
    const user = await openSignUp()
    await user.type(screen.getByLabelText('Email'), 'not-an-email')
    await user.type(screen.getByLabelText('Username'), 'x')
    await user.type(screen.getByLabelText('Password'), 'short')
    await user.type(screen.getByLabelText('Confirm password'), 'other')
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(screen.getByText('Enter your first name')).toBeInTheDocument()
    expect(screen.getByText('Enter a valid email address')).toBeInTheDocument()
    expect(screen.getByText('3–32 letters, numbers, dots, dashes or underscores')).toBeInTheDocument()
    expect(screen.getByText('At least 8 characters')).toBeInTheDocument()
    expect(screen.getByText('Passwords don’t match')).toBeInTheDocument()
    expect(api.signup).not.toHaveBeenCalled()
  })

  it('refuses names and passwords longer than the server accepts', async () => {
    const user = await openSignUp()
    const tooLongPassword = 'p'.repeat(1025)
    await user.click(screen.getByLabelText('First name'))
    await user.paste('A'.repeat(101))
    await user.click(screen.getByLabelText('Last name'))
    await user.paste('L'.repeat(101))
    await user.type(screen.getByLabelText('Email'), 'ada@example.com')
    await user.type(screen.getByLabelText('Username'), 'ada')
    await user.click(screen.getByLabelText('Password'))
    await user.paste(tooLongPassword)
    await user.click(screen.getByLabelText('Confirm password'))
    await user.paste(tooLongPassword)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(screen.getAllByText('At most 100 characters')).toHaveLength(2)
    expect(screen.getByText('At most 1024 characters')).toBeInTheDocument()
    expect(api.signup).not.toHaveBeenCalled()
  })

  it('creates the account and rates the password', async () => {
    const user = await openSignUp()
    await user.type(screen.getByLabelText('First name'), ' Ada ')
    await user.type(screen.getByLabelText('Last name'), 'Lovelace')
    await user.type(screen.getByLabelText('Email'), 'ada@example.com')
    await user.type(screen.getByLabelText('Username'), 'ada.l')
    // Once typed in, the strength meter is part of the field's label, hence the pattern.
    await user.type(screen.getByLabelText(/^Password/), 'abc')
    expect(screen.getByText('Weak')).toBeInTheDocument()
    await user.type(screen.getByLabelText(/^Password/), 'Def12!x')
    expect(screen.getByText('Strong')).toBeInTheDocument()
    await user.type(screen.getByLabelText('Confirm password'), 'abcDef12!x')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    await waitFor(() =>
      expect(api.signup).toHaveBeenCalledWith({
        username: 'ada.l',
        password: 'abcDef12!x',
        first_name: 'Ada',
        last_name: 'Lovelace',
        email: 'ada@example.com',
      }),
    )
  })

  it('shows the server’s answer when the account cannot be created', async () => {
    api.signup.mockRejectedValueOnce(new AgentError('That username is already taken'))
    const user = await openSignUp()
    await user.type(screen.getByLabelText('First name'), 'Ada')
    await user.type(screen.getByLabelText('Email'), 'ada@example.com')
    await user.type(screen.getByLabelText('Username'), 'taken')
    await user.type(screen.getByLabelText('Password'), 'long-enough')
    await user.type(screen.getByLabelText('Confirm password'), 'long-enough')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Create account' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('That username is already taken')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(screen.getByRole('heading', { name: 'Welcome back' })).toBeInTheDocument()
  })
})
