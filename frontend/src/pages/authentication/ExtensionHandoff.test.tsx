import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, waitFor } from '../../test/utils/test-utils';
import { mockUser } from '../../test/mocks/api';
import ExtensionHandoff from './ExtensionHandoff';

const EXTENSION_ID = 'dbglgmnnfandmnacdpibkfggkadjikkg';
const REDIRECT_URI = `chrome-extension://${EXTENSION_ID}/auth-callback.html`;
const CHALLENGE = 'E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM';

vi.mock('../../api/identityClient', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('../../api/identityClient')>();
  return {
    ...actual,
    getIdentityClient: () => ({ getAccessToken: () => 'access-token' }),
    identityUrl: (path: string) => `https://api.test${path}`,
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

describe('ExtensionHandoff page', () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubEnv('VITE_ALLOWED_EXTENSION_IDS', EXTENSION_ID);
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
    fetchMock.mockReset();
    replace.mockReset();
  });

  it('posts the PKCE challenge and hands the code back in the fragment', async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ code: 'one-time-code', expires_in: 60 }), {
        status: 200,
      })
    );

    renderHandoff(handoffRoute());

    await waitFor(() => {
      expect(replace).toHaveBeenCalledWith(
        `${REDIRECT_URI}#code=one-time-code&state=nonce-1`
      );
    });
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe('https://api.test/api/auth/extension/handoff');
    const body = init?.body;
    expect(typeof body).toBe('string');
    expect(JSON.parse(typeof body === 'string' ? body : '')).toEqual({
      code_challenge: CHALLENGE,
      code_challenge_method: 'S256',
      redirect_uri: REDIRECT_URI,
    });
  });

  it('asks for an extension update when the backend finds no usable challenge', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({ error_code: 'HANDOFF_INVALID_REQUEST', message: 'x' }),
        { status: 400 }
      )
    );

    renderHandoff(handoffRoute({ code_challenge: '' }));

    await waitFor(() => {
      expect(screen.getByText(/extension is out of date/i)).toBeInTheDocument();
    });
    expect(replace).not.toHaveBeenCalled();
  });

  it('refuses an extension that is not on the allowlist without calling the backend', async () => {
    renderHandoff(
      handoffRoute({
        redirect_uri:
          'chrome-extension://aaaabbbbccccddddeeeeffffgggghhhh/x.html',
      })
    );

    await waitFor(() => {
      expect(
        screen.getByText(/that extension is not recognised/i)
      ).toBeInTheDocument();
    });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
  });

  it('reports any other refusal generically', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({ error_code: 'HANDOFF_SCHEME_NOT_ALLOWED' }),
        { status: 400 }
      )
    );

    renderHandoff(handoffRoute());

    await waitFor(() => {
      expect(
        screen.getByText(/the sign in service refused the handoff/i)
      ).toBeInTheDocument();
    });
  });
});
