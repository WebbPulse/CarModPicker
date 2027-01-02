/**
 * A sign-in answer that names no account, driven through the real auth client
 * and the real route guards: the person ends on the sign-in page under a clear
 * error, and nothing reloads or refreshes again.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import {
  mockFetch,
  stubAuthClient,
  tokenResponse,
  unauthorizedResponse,
  type RouteTable,
} from '@webbpulse/auth/testing';
import GuestRoute from '../../components/routes/GuestRoute';
import ProtectedRoute from '../../components/routes/ProtectedRoute';
import { TypedAuthProvider } from '../../hooks/useAuth';
import {
  ACCOUNT_UNKNOWN_MESSAGE,
  handleSessionEnded,
} from '../../lib/sessionEnded';
import type { UserRead } from '../../types/Api';
import Login from './Login';

vi.mock('../../api/identityClient', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('../../api/identityClient')>();
  return {
    ...actual,
    passkeyLoginAvailability: () => Promise.resolve('unavailable'),
    oauthProviders: () => Promise.resolve([]),
  };
});

const reload = vi.fn();

/**
 * Mounts the guarded routes over a client whose server answers `routes`.
 *
 * @param path - The route to open.
 * @param routes - What the identity service answers.
 * @returns The paths requested so far, in order.
 */
const open = (path: string, routes: RouteTable): (() => string[]) => {
  const server = mockFetch(routes);
  const client = stubAuthClient<UserRead>({
    fetch: server.fetch,
    onSessionEnded: handleSessionEnded,
  });
  render(
    <TypedAuthProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<GuestRoute />}>
            <Route path="/login" element={<Login />} />
          </Route>
          <Route element={<ProtectedRoute />}>
            <Route path="/builder" element={<div>builder</div>} />
          </Route>
          <Route path="/" element={<div>home</div>} />
        </Routes>
      </MemoryRouter>
    </TypedAuthProvider>
  );
  return () => server.requests.map((request) => request.path);
};

/** Waits long enough for a stray refresh or navigation to show itself. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 50));

beforeEach(() => {
  reload.mockClear();
  vi.stubGlobal('location', { ...window.location, reload });
});

afterEach(() => {
  vi.unstubAllGlobals();
  globalThis.history.replaceState(null, '', '/');
});

describe('a sign-in answer that names no account', () => {
  it('leaves a password sign-in on the form with the reason', async () => {
    const paths = open('/login', {
      'POST /api/auth/refresh': unauthorizedResponse(),
      'POST /api/auth/login': tokenResponse('opaque'),
    });
    fireEvent.change(
      await screen.findByPlaceholderText(/enter your username or email/i),
      { target: { value: 'me' } }
    );
    fireEvent.change(screen.getByPlaceholderText(/enter your password/i), {
      target: { value: 'pw' },
    });
    fireEvent.click(screen.getByTestId('login-submit'));

    expect(await screen.findByText(ACCOUNT_UNKNOWN_MESSAGE)).toBeVisible();
    await settle();
    expect(screen.getByTestId('login-submit')).toBeEnabled();
    expect(paths()).toEqual(['/api/auth/refresh', '/api/auth/login']);
    expect(reload).not.toHaveBeenCalled();
  });

  it('sends a page load on a signed-in route to the form, after one refresh', async () => {
    const paths = open('/builder', {
      'POST /api/auth/refresh': tokenResponse('opaque'),
    });

    expect(await screen.findByText(ACCOUNT_UNKNOWN_MESSAGE)).toBeVisible();
    await settle();
    expect(screen.queryByText('builder')).toBeNull();
    expect(paths()).toEqual(['/api/auth/refresh']);
    expect(reload).not.toHaveBeenCalled();
  });

  it('keeps a provider sign-in on the form instead of moving on signed out', async () => {
    globalThis.history.replaceState(null, '', '/login?oauth=success');
    vi.stubGlobal('location', {
      ...window.location,
      href: window.location.href,
      reload,
    });
    const paths = open('/login', {
      'POST /api/auth/refresh': tokenResponse('opaque'),
    });

    expect(await screen.findByText(ACCOUNT_UNKNOWN_MESSAGE)).toBeVisible();
    await settle();
    expect(screen.queryByText('home')).toBeNull();
    expect(paths()).toEqual(['/api/auth/refresh']);
    expect(reload).not.toHaveBeenCalled();
  });
});
