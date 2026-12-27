import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import type { ExtensionHandoffMintOutcome } from '@webbpulse/auth';
import { render, screen, waitFor } from '../../test/utils/test-utils';
import { mockUser } from '../../test/mocks/api';
import ExtensionHandoff from './ExtensionHandoff';

const EXTENSION_ID = 'dbglgmnnfandmnacdpibkfggkadjikkg';
const REDIRECT_URI = `chrome-extension://${EXTENSION_ID}/auth-callback.html`;
const CHALLENGE = 'E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM';
const CALLBACK_URL = `${REDIRECT_URI}#code=one-time-code&state=nonce-1`;

const mintExtensionHandoff =
  vi.fn<
    (input: {
      codeChallenge: string;
      redirectUri: string;
      state?: string;
    }) => Promise<ExtensionHandoffMintOutcome>
  >();
let clientIsNull = false;

vi.mock('../../api/identityClient', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('../../api/identityClient')>();
  return {
    ...actual,
    getIdentityClient: () => (clientIsNull ? null : { mintExtensionHandoff }),
  };
});

const authenticatedState = {
  isAuthenticated: true,
  user: mockUser,
  isLoading: false,
};

/**
 * The handoff page route with the extension's launch parameters.
 *
 * @param extra - Query parameters to add or override.
 * @returns The route to render.
 */
const handoffRoute = (extra: Record<string, string> = {}): string => {
  const query = new URLSearchParams({
    redirect_uri: REDIRECT_URI,
    state: 'nonce-1',
    code_challenge: CHALLENGE,
    ...extra,
  });
  return `/auth/extension-handoff?${query.toString()}`;
};

const replace = vi.fn<(url: string) => void>();

/**
 * Render the page at `route` with `location.replace` captured.
 *
 * The location stub is a snapshot, so the route is pushed first for the router to read it.
 *
 * @param route - The page route with its query string.
 * @returns The render result.
 */
const renderHandoff = (route: string) => {
  window.history.pushState({}, 'Test page', route);
  vi.stubGlobal('location', { ...window.location, replace });
  return render(<ExtensionHandoff />, {
    initialAuthState: authenticatedState,
    route,
  });
};

/**
 * A refusal the shared client answers with.
 *
 * @param reason - The refusal reason.
 * @returns The outcome.
 */
const refusal = (
  reason: Exclude<ExtensionHandoffMintOutcome, { ok: true }>['reason']
): ExtensionHandoffMintOutcome => ({
  ok: false,
  reason,
  code: undefined,
  message: 'package message',
});

describe('ExtensionHandoff page', () => {
  beforeEach(() => {
    clientIsNull = false;
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    mintExtensionHandoff.mockReset();
    replace.mockReset();
  });

  it('mints through the shared client and hands the code back in the fragment', async () => {
    mintExtensionHandoff.mockResolvedValue({
      ok: true,
      code: 'one-time-code',
      expiresIn: 60,
      target: {
        kind: 'chrome-extension',
        extensionId: EXTENSION_ID,
        redirectUri: REDIRECT_URI,
      },
      callbackUrl: CALLBACK_URL,
    });

    renderHandoff(handoffRoute());

    await waitFor(() => {
      expect(replace).toHaveBeenCalledWith(CALLBACK_URL);
    });
    expect(mintExtensionHandoff).toHaveBeenCalledTimes(1);
    expect(mintExtensionHandoff).toHaveBeenCalledWith({
      codeChallenge: CHALLENGE,
      redirectUri: REDIRECT_URI,
      state: 'nonce-1',
    });
    expect(screen.getByText(/returning to the extension/i)).toBeInTheDocument();
  });

  it('passes a missing challenge through so the client refuses it', async () => {
    mintExtensionHandoff.mockResolvedValue(refusal('invalid-request'));

    renderHandoff(handoffRoute({ code_challenge: '' }));

    await waitFor(() => {
      expect(screen.getByText(/extension is out of date/i)).toBeInTheDocument();
    });
    expect(mintExtensionHandoff).toHaveBeenCalledWith(
      expect.objectContaining({ codeChallenge: '' })
    );
    expect(replace).not.toHaveBeenCalled();
  });

  it('refuses an extension the allowlist does not name', async () => {
    mintExtensionHandoff.mockResolvedValue(refusal('scheme-not-allowed'));

    renderHandoff(handoffRoute());

    await waitFor(() => {
      expect(
        screen.getByText(/that extension is not recognised/i)
      ).toBeInTheDocument();
    });
    expect(replace).not.toHaveBeenCalled();
  });

  it('says the handoff is coming soon when the service does not offer it', async () => {
    mintExtensionHandoff.mockResolvedValue(refusal('unavailable'));

    renderHandoff(handoffRoute());

    await waitFor(() => {
      expect(screen.getByText(/not switched on/i)).toBeInTheDocument();
    });
    expect(replace).not.toHaveBeenCalled();
  });

  it('asks the user to wait when rate limited', async () => {
    mintExtensionHandoff.mockResolvedValue(refusal('rate-limited'));

    renderHandoff(handoffRoute());

    await waitFor(() => {
      expect(
        screen.getByText(/too many sign in attempts/i)
      ).toBeInTheDocument();
    });
  });

  it('reports a session the service would not hand off generically', async () => {
    mintExtensionHandoff.mockResolvedValue(refusal('not-authenticated'));

    renderHandoff(handoffRoute());

    await waitFor(() => {
      expect(
        screen.getByText(/the sign in service refused the handoff/i)
      ).toBeInTheDocument();
    });
  });

  it('reports an unreachable service when the client throws', async () => {
    mintExtensionHandoff.mockRejectedValue(new Error('network down'));

    renderHandoff(handoffRoute());

    await waitFor(() => {
      expect(
        screen.getByText(/could not reach the sign in service/i)
      ).toBeInTheDocument();
    });
    expect(replace).not.toHaveBeenCalled();
  });

  it('refuses when sign in is not available in this deployment', async () => {
    clientIsNull = true;

    renderHandoff(handoffRoute());

    await waitFor(() => {
      expect(
        screen.getByText(/sign in is not available in this deployment/i)
      ).toBeInTheDocument();
    });
    expect(mintExtensionHandoff).not.toHaveBeenCalled();
  });
});
