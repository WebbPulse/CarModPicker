/**
 * Tests for which paths App shows ads on and loads the ad script for.
 */

import { act, render, screen } from '@testing-library/react';
import {
  createMemoryRouter,
  RouterProvider,
  type RouteObject,
} from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';

vi.mock('./hooks/useAuth', () => ({
  useAuth: () => ({
    isAuthenticated: false,
    isLoading: false,
    user: null,
    setUser: vi.fn(),
    logout: vi.fn(),
    reloadUser: vi.fn(),
  }),
}));

vi.mock('./components/shell/BetaBanner', () => ({
  default: () => null,
}));

vi.mock('./hooks/useAppSettings', () => ({
  useAppSettings: () => ({
    settings: { premium_disabled: false },
    isLoading: false,
    refresh: vi.fn(),
    setSettings: vi.fn(),
  }),
}));

/** A ResizeObserver that never reports, which jsdom lacks. */
class ResizeObserverStub {
  observe = vi.fn();
  unobserve = vi.fn();
  disconnect = vi.fn();
}

const ROUTES: RouteObject[] = [{ path: '*', element: <App /> }];

/** Every ad loader script in the document. */
const adScripts = () =>
  document.querySelectorAll('script[src*="googlesyndication"]');

/** Every ad column on the page. */
const adColumns = () => screen.queryAllByLabelText(/^Advertisement/);

/** Renders the app at a path. */
const openApp = (path: string) => {
  const router = createMemoryRouter(ROUTES, { initialEntries: [path] });
  render(<RouterProvider router={router} />);
  return router;
};

describe('App ads', () => {
  beforeEach(() => {
    vi.stubGlobal('ResizeObserver', ResizeObserverStub);
    adScripts().forEach((script) => {
      script.remove();
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('shows ad columns and loads the ad script on a page that carries ads', () => {
    openApp('/nonexistent-page');
    expect(adColumns()).toHaveLength(2);
    expect(adScripts()).toHaveLength(1);
  });

  it('shows no ad and loads no ad script on the unsubscribe page', async () => {
    openApp('/alerts/unsubscribe');
    expect(
      await screen.findByText('Invalid or expired link')
    ).toBeInTheDocument();
    expect(adColumns()).toHaveLength(0);
    expect(adScripts()).toHaveLength(0);
  });

  it.each([
    '/alerts/unsubscribe#token=abc',
    '/reset-password?token=abc',
    '/verify-email?token=abc',
    '/verify-email-change?token=abc',
    '/checkout?status=success&session_id=abc',
    '/extension-auth?extensionId=abc&state=abc',
    '/auth/extension-handoff?state=abc',
    '/login?returnTo=%2Fextension-auth%3Fstate%3Dabc',
  ])('shows no ad column and loads no ad script on %s', (path) => {
    openApp(path);
    expect(adColumns()).toHaveLength(0);
    expect(adScripts()).toHaveLength(0);
  });

  it('still loads the ad script on the landing page', () => {
    openApp('/');
    expect(adColumns()).toHaveLength(0);
    expect(adScripts()).toHaveLength(1);
  });

  it('loads the ad script once the visitor leaves a token page', async () => {
    const router = openApp('/reset-password?token=abc');
    await act(() => router.navigate('/nonexistent-page'));
    expect(adScripts()).toHaveLength(1);
  });
});
