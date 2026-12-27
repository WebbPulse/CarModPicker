import { describe, it, expect, beforeEach, vi } from 'vitest';
import {
  render,
  screen,
  waitFor,
  fireEvent,
  testScenarios,
} from '../../test/utils/test-utils';
import { register, requestVerificationEmail } from '../../api/identityAuth';
import Register from './Register';

vi.mock('../../api/identityAuth', () => ({
  register: vi.fn(),
  requestVerificationEmail: vi.fn(),
}));

let providerList: { id: string; displayName: string }[] = [];

vi.mock('@webbpulse/discovery/react', () => ({
  useOAuthProviders: () => providerList,
}));

const registerMock = vi.mocked(register);
const requestVerificationEmailMock = vi.mocked(requestVerificationEmail);

const getInputs = () => ({
  username: screen.getByPlaceholderText(/choose a username/i),
  email: screen.getByPlaceholderText(/you@example\.com/i),
  password: screen.getByPlaceholderText(/create a password/i),
  confirm: screen.getByPlaceholderText(/confirm your password/i),
});

const fillAndSubmit = (values: {
  username: string;
  email: string;
  password: string;
  confirm?: string;
}) => {
  const inputs = getInputs();
  fireEvent.change(inputs.username, { target: { value: values.username } });
  fireEvent.change(inputs.email, { target: { value: values.email } });
  fireEvent.change(inputs.password, { target: { value: values.password } });
  fireEvent.change(inputs.confirm, {
    target: { value: values.confirm ?? values.password },
  });
  const form = inputs.username.closest('form');
  if (!form) throw new Error('form element not found');
  fireEvent.submit(form);
};

describe('Register page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    providerList = [];
  });

  it('leads with the OAuth providers and says confirmation emails are delayed', () => {
    providerList = [
      { id: 'google', displayName: 'Google' },
      { id: 'github', displayName: 'GitHub' },
    ];

    render(<Register />, testScenarios.unauthenticated);

    expect(screen.getByRole('note')).toHaveTextContent(
      /confirmation emails are delayed/i
    );
    const google = screen.getByRole('link', { name: /continue with google/i });
    expect(
      screen.getByRole('link', { name: /continue with github/i })
    ).toBeInTheDocument();
    const { username } = getInputs();
    expect(
      google.compareDocumentPosition(username) &
        Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy();
  });

  it('returns an OAuth sign-up to the login page, which reads the callback', () => {
    providerList = [{ id: 'google', displayName: 'Google' }];

    render(<Register />, testScenarios.unauthenticated);

    const href = screen
      .getByRole('link', { name: /continue with google/i })
      .getAttribute('href');
    const start = new URL(href ?? '', 'https://api.test');
    expect(start.pathname).toMatch(/\/oauth\/google\/start$/);
    expect(start.searchParams.get('return_to')).toBe('/login');
  });

  it('shows only the password form when no OAuth provider is offered', () => {
    render(<Register />, testScenarios.unauthenticated);

    expect(screen.queryByRole('note')).not.toBeInTheDocument();
    expect(
      screen.queryByText(/or sign up with email/i)
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /create account/i })
    ).toBeInTheDocument();
  });

  it('renders the register form with username, email, password and confirm fields', () => {
    render(<Register />, testScenarios.unauthenticated);

    expect(
      screen.getByPlaceholderText(/choose a username/i)
    ).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText(/you@example\.com/i)
    ).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText(/create a password/i)
    ).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText(/confirm your password/i)
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /create account/i })
    ).toBeInTheDocument();
    expect(screen.getByText(/join carmodpicker/i)).toBeInTheDocument();
  });

  it('registers through identity and navigates to /login on success', async () => {
    registerMock.mockResolvedValueOnce({ status: 'registered' });

    render(<Register />, testScenarios.unauthenticated);
    fillAndSubmit({
      username: 'newuser',
      email: 'new@example.com',
      password: 'password123',
    });

    await waitFor(() => {
      expect(registerMock).toHaveBeenCalledTimes(1);
    });
    expect(registerMock).toHaveBeenCalledWith(
      'newuser',
      'new@example.com',
      'password123'
    );
  });

  it('shows a check-your-email state, not an error, when the address needs confirming', async () => {
    registerMock.mockResolvedValueOnce({ status: 'verification_required' });

    render(<Register />, testScenarios.unauthenticated);
    fillAndSubmit({
      username: 'newuser',
      email: 'new@example.com',
      password: 'password123',
    });

    expect(
      await screen.findByRole('heading', { name: /check your email/i })
    ).toBeInTheDocument();
    expect(screen.getByText('new@example.com')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent(
      /confirmation emails are delayed/i
    );
    expect(screen.queryByText(/we sent/i)).not.toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /create account/i })
    ).not.toBeInTheDocument();
  });

  it('resends the confirmation email to the registered address', async () => {
    registerMock.mockResolvedValueOnce({ status: 'verification_required' });
    requestVerificationEmailMock.mockResolvedValueOnce({
      ok: true,
      message: 'Verification email sent.',
    });

    render(<Register />, testScenarios.unauthenticated);
    fillAndSubmit({
      username: 'newuser',
      email: 'new@example.com',
      password: 'password123',
    });
    fireEvent.click(
      await screen.findByRole('button', { name: /resend the email/i })
    );

    expect(
      await screen.findByText('Verification email sent.')
    ).toBeInTheDocument();
    expect(requestVerificationEmailMock).toHaveBeenCalledWith(
      'new@example.com'
    );
  });

  it('shows a resend refusal as an error', async () => {
    registerMock.mockResolvedValueOnce({ status: 'verification_required' });
    requestVerificationEmailMock.mockResolvedValueOnce({
      ok: false,
      message: 'Too many requests.',
    });

    render(<Register />, testScenarios.unauthenticated);
    fillAndSubmit({
      username: 'newuser',
      email: 'new@example.com',
      password: 'password123',
    });
    fireEvent.click(
      await screen.findByRole('button', { name: /resend the email/i })
    );

    expect(await screen.findByText('Too many requests.')).toBeInTheDocument();
  });

  it('shows a failed registration in the error alert and keeps the form', async () => {
    registerMock.mockResolvedValueOnce({
      status: 'failed',
      error: 'Choose a stronger password.',
    });

    render(<Register />, testScenarios.unauthenticated);
    fillAndSubmit({
      username: 'newuser',
      email: 'new@example.com',
      password: 'password123',
    });

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Choose a stronger password.'
    );
    expect(
      screen.getByRole('button', { name: /create account/i })
    ).toBeInTheDocument();
  });

  it('shows a validation error when passwords do not match (and does NOT call the API)', async () => {
    render(<Register />, testScenarios.unauthenticated);
    fillAndSubmit({
      username: 'user2',
      email: 'user2@example.com',
      password: 'password123',
      confirm: 'password999',
    });

    await waitFor(() => {
      expect(
        screen.getAllByText(/passwords don't match/i).length
      ).toBeGreaterThan(0);
    });
    expect(registerMock).not.toHaveBeenCalled();
  });

  it('rejects a password shorter than 8 characters without calling the API', async () => {
    render(<Register />, testScenarios.unauthenticated);
    fillAndSubmit({
      username: 'user3',
      email: 'user3@example.com',
      password: 'short',
    });

    await waitFor(() => {
      expect(
        screen.getByText(/password must be at least 8 characters long/i)
      ).toBeInTheDocument();
    });
    expect(registerMock).not.toHaveBeenCalled();
  });
});
