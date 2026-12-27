import { describe, it, expect, beforeEach, vi } from 'vitest';
import { fireEvent, render, screen } from '../../test/utils/test-utils';

const confirmEmailVerification = vi.fn();
const requestEmailVerification = vi.fn();
let clientIsNull = false;

vi.mock('../../api/identityClient', () => ({
  getIdentityClient: () =>
    clientIsNull
      ? null
      : { confirmEmailVerification, requestEmailVerification },
  identityOriginFrom: (v: string) => v,
  resetIdentityClientForTests: () => undefined,
}));

import VerifyEmailToken from './VerifyEmailToken';

/**
 * Put a token in the URL the way a mailed link would. Relative, because
 * jsdom refuses a `replaceState` that changes the origin.
 */
const arriveWithToken = (token: string | null) => {
  window.history.replaceState(
    {},
    '',
    token === null ? '/verify-email' : `/verify-email?token=${token}`
  );
};

/** The server's answer to an expired, used or unknown link. */
const REFUSED = {
  ok: false,
  reason: 'invalid-link',
  message: 'This link is no longer valid. Sign in and request a new one.',
};

/** Fill in the form an unusable link shows, and submit it. */
const askForNewLink = async (email: string) => {
  fireEvent.change(await screen.findByLabelText('Email'), {
    target: { value: email },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Send a new link' }));
};

beforeEach(() => {
  vi.clearAllMocks();
  clientIsNull = false;
  arriveWithToken('tok-1');
});

describe('VerifyEmailToken', () => {
  it('confirms the token and reports success', async () => {
    confirmEmailVerification.mockResolvedValue({ ok: true });
    render(<VerifyEmailToken />);
    expect(await screen.findByText(/email verified/i)).toBeInTheDocument();
    expect(confirmEmailVerification).toHaveBeenCalledWith({ token: 'tok-1' });
  });

  it('spends the token exactly once across a strict mode double mount', async () => {
    confirmEmailVerification.mockResolvedValue({ ok: true });
    const { rerender } = render(<VerifyEmailToken />);
    rerender(<VerifyEmailToken />);
    await screen.findByText(/email verified/i);
    expect(confirmEmailVerification).toHaveBeenCalledTimes(1);
  });

  it('says a refused link is spent rather than asking for a sign in', async () => {
    confirmEmailVerification.mockResolvedValue(REFUSED);
    render(<VerifyEmailToken />);
    expect(
      await screen.findByText(/expired or was already used/i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/sign in and request/i)).toBeNull();
  });

  it('mails a new link from an expired one without a session', async () => {
    confirmEmailVerification.mockResolvedValue(REFUSED);
    requestEmailVerification.mockResolvedValue({ ok: true });
    render(<VerifyEmailToken />);
    await askForNewLink(' user@example.com ');
    expect(
      await screen.findByText(/if that address has an account/i)
    ).toBeInTheDocument();
    expect(requestEmailVerification).toHaveBeenCalledWith({
      email: 'user@example.com',
    });
    expect(
      screen.queryByRole('button', { name: 'Send a new link' })
    ).toBeNull();
  });

  it('does not repeat what the server says about the address', async () => {
    confirmEmailVerification.mockResolvedValue(REFUSED);
    requestEmailVerification.mockResolvedValue({
      ok: true,
      detail: 'Sent to a known account.',
    });
    render(<VerifyEmailToken />);
    await askForNewLink('user@example.com');
    await screen.findByText(/if that address has an account/i);
    expect(screen.queryByText(/known account/i)).toBeNull();
  });

  it('keeps the form when the new link could not be sent', async () => {
    confirmEmailVerification.mockResolvedValue(REFUSED);
    requestEmailVerification.mockResolvedValue({
      ok: false,
      reason: 'rate-limited',
      message: 'Too many requests. Try again later.',
    });
    render(<VerifyEmailToken />);
    await askForNewLink('user@example.com');
    expect(await screen.findByText(/too many requests/i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'Send a new link' })
    ).toBeEnabled();
  });

  it('says so when the request for a new link gets no answer', async () => {
    confirmEmailVerification.mockResolvedValue(REFUSED);
    requestEmailVerification.mockRejectedValue(new Error('offline'));
    render(<VerifyEmailToken />);
    await askForNewLink('user@example.com');
    expect(
      await screen.findByText(/could not reach the server/i)
    ).toBeInTheDocument();
  });

  it('asks for an address before calling the server', async () => {
    confirmEmailVerification.mockResolvedValue(REFUSED);
    render(<VerifyEmailToken />);
    await askForNewLink('   ');
    expect(await screen.findByText(/cannot be empty/i)).toBeInTheDocument();
    expect(requestEmailVerification).not.toHaveBeenCalled();
  });

  it('renders a rate limited refusal', async () => {
    confirmEmailVerification.mockResolvedValue({
      ok: false,
      reason: 'rate-limited',
      message: 'Too many attempts. Wait a few minutes, then try again.',
    });
    render(<VerifyEmailToken />);
    expect(await screen.findByText(/too many attempts/i)).toBeInTheDocument();
  });

  it('reports a missing token rather than calling the server', async () => {
    arriveWithToken(null);
    render(<VerifyEmailToken />);
    expect(await screen.findByText(/missing its token/i)).toBeInTheDocument();
    expect(screen.getByLabelText('Email')).toBeInTheDocument();
    expect(confirmEmailVerification).not.toHaveBeenCalled();
  });

  it('survives a network failure with a retryable message', async () => {
    confirmEmailVerification.mockRejectedValue(new Error('offline'));
    render(<VerifyEmailToken />);
    expect(
      await screen.findByText(/check your connection/i)
    ).toBeInTheDocument();
    expect(screen.queryByLabelText('Email')).toBeNull();
  });

  it('says verification is unavailable in bearer mode', async () => {
    clientIsNull = true;
    render(<VerifyEmailToken />);
    expect(
      await screen.findByText(/not available in this deployment/i)
    ).toBeInTheDocument();
    expect(confirmEmailVerification).not.toHaveBeenCalled();
  });
});
