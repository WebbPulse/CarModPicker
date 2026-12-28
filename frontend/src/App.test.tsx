/**
 * Covers the app shell around the routes: no page shows an active-development
 * notice, and the sticky region holds nothing but the header.
 */

import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import {
  createAuthWrapper,
  createStubAuthClient,
} from '@webbpulse/auth/testing';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import App from './App';
import { TypedAuthProvider } from './hooks/useAuth';
import { mockUser } from './test/mocks/api';
import type { UserRead } from './types/Api';

vi.mock('@webbpulse/app-shell', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@webbpulse/app-shell')>()),
  lazyWithRecovery: () => () => <p>Page content</p>,
}));

vi.mock('./hooks/useAppSettings', () => ({
  useAppSettings: () => ({
    settings: { premium_disabled: false },
    isLoading: false,
    refresh: vi.fn(),
    setSettings: vi.fn(),
  }),
}));

/** An inert ResizeObserver, which jsdom lacks and the ad columns construct. */
class ResizeObserverStub implements ResizeObserver {
  /** Ignores the target. */
  observe(): void {}
  /** Ignores the target. */
  unobserve(): void {}
  /** Has nothing to release. */
  disconnect(): void {}
}

/**
 * Renders the app shell at a path and waits for its page to mount.
 *
 * @param path - The route to open.
 * @param signedIn - Whether the session starts signed in.
 */
async function renderShell(path: string, signedIn: boolean): Promise<void> {
  const stub = createStubAuthClient<UserRead>(
    signedIn ? { user: { ...mockUser, email_verified: true } } : 'signed-out'
  );
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
    { wrapper: createAuthWrapper(stub, { provider: TypedAuthProvider }) }
  );
  await screen.findByText('Page content');
}

describe('App shell', () => {
  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', ResizeObserverStub);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  describe.each([
    { session: 'signed out', signedIn: false },
    { session: 'signed in', signedIn: true },
  ])('$session', ({ signedIn }) => {
    it.each(['/', '/builder', '/build-lists', '/search'])(
      'shows no active-development notice at %s',
      async (path) => {
        await renderShell(path, signedIn);

        expect(
          screen.queryByText(/under active development/i)
        ).not.toBeInTheDocument();
        expect(screen.queryByText(/data wipes/i)).not.toBeInTheDocument();
      }
    );
  });

  it('keeps only the header in the sticky region', async () => {
    await renderShell('/', false);

    const header = screen.getAllByRole('banner')[0];
    expect(header?.parentElement?.children).toHaveLength(1);
  });
});
