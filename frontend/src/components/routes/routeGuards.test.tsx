/**
 * The three session guards read `{ isAuthenticated, isLoading }` (and `user`,
 * and `isBusy` in GuestRoute) from the `@webbpulse/auth` store. `isLoading` is
 * true only until the session first settles, so it gates the spinner, and
 * `isAuthenticated` holds through an in-flight call on a live session, so the
 * redirect does not fire on the loading status a token call passes through.
 * These tests mount the guards over the real store to hold both halves.
 */

import { act, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { useState, type ReactNode } from 'react';
import {
  createAuthWrapper,
  createStubAuthClient,
  type StubAuthSession,
} from '@webbpulse/auth/testing';
import EmailVerifiedRoute from './EmailVerifiedRoute';
import GuestRoute from './GuestRoute';
import ProtectedRoute from './ProtectedRoute';
import { TypedAuthProvider } from '../../hooks/useAuth';
import { mockUser } from '../../test/mocks/api';
import type { UserRead } from '../../types/Api';

/**
 * A child that stamps a fresh number into state on every mount, so a test can
 * tell a surviving element from a remounted replacement.
 */
function MountCounter({ label }: { label: string }) {
  const [instance] = useState(() => {
    mountCount += 1;
    return mountCount;
  });
  return (
    <div data-testid="counted" data-instance={instance}>
      {label}
    </div>
  );
}

let mountCount = 0;

/**
 * Mounts a guard over a stub session, with a page on each side of it.
 *
 * @param guard - The guard route element under test.
 * @param session - The session the stub starts in; `'unknown'` is a store no
 *   refresh has settled yet.
 * @param initialPath - The path the router starts at.
 * @returns The render result and the stub driving the session.
 */
function mountGuard(
  guard: ReactNode,
  session: StubAuthSession<UserRead> | 'unknown',
  initialPath = '/private'
) {
  const stub = createStubAuthClient<UserRead>(
    session === 'unknown' ? 'loading' : session
  );
  if (session === 'unknown') stub.patch({ status: 'unknown' });
  const Wrapper = createAuthWrapper(stub, { provider: TypedAuthProvider });
  const view = render(
    <Wrapper>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route element={guard}>
            <Route path="/private" element={<MountCounter label="private" />} />
            <Route path="/guest" element={<MountCounter label="guest" />} />
          </Route>
          <Route path="/login" element={<div>login page</div>} />
          <Route path="/verify-email" element={<div>verify page</div>} />
          <Route path="/" element={<div>home</div>} />
        </Routes>
      </MemoryRouter>
    </Wrapper>
  );
  return { ...view, stub };
}

describe('ProtectedRoute', () => {
  it('renders a spinner until the first refresh settles', () => {
    mountGuard(<ProtectedRoute />, 'unknown');
    expect(screen.getByRole('status', { name: 'Loading' })).toBeInTheDocument();
  });

  it('renders the outlet for a signed in user', () => {
    mountGuard(<ProtectedRoute />, { user: mockUser });
    expect(screen.getByText('private')).toBeInTheDocument();
  });

  it('redirects a signed out user to login', () => {
    mountGuard(<ProtectedRoute />, 'signed-out');
    expect(screen.getByText('login page')).toBeInTheDocument();
  });

  it('keeps the page mounted when a later call goes back to loading', () => {
    const { stub } = mountGuard(<ProtectedRoute />, { user: mockUser });
    const before = screen.getByTestId('counted');

    act(() => stub.patch({ status: 'loading' }));

    expect(screen.queryByRole('status', { name: 'Loading' })).toBeNull();
    expect(screen.getByTestId('counted')).toBe(before);
  });

  it('does not redirect on the anonymous status a token call passes through', () => {
    const { stub } = mountGuard(<ProtectedRoute />, { user: mockUser });

    act(() => stub.patch({ status: 'loading' }));

    expect(screen.queryByText('login page')).toBeNull();
    expect(screen.getByTestId('counted')).toBeInTheDocument();
  });
});

describe('GuestRoute', () => {
  it('renders the outlet for a signed out user', () => {
    mountGuard(<GuestRoute />, 'signed-out', '/guest');
    expect(screen.getByText('guest')).toBeInTheDocument();
  });

  it('redirects a signed in user home', () => {
    mountGuard(<GuestRoute />, { user: mockUser }, '/guest');
    expect(screen.getByText('home')).toBeInTheDocument();
  });

  it('renders a spinner while the first session call is in flight', () => {
    mountGuard(<GuestRoute />, 'loading', '/guest');
    expect(screen.getByRole('status', { name: 'Loading' })).toBeInTheDocument();
  });

  it('keeps the page mounted when a later call goes back to loading', () => {
    const { stub } = mountGuard(<GuestRoute />, 'signed-out', '/guest');
    const before = screen.getByTestId('counted');
    const instance = before.getAttribute('data-instance');

    act(() => stub.patch({ status: 'loading' }));

    expect(screen.queryByRole('status', { name: 'Loading' })).toBeNull();
    const after = screen.getByTestId('counted');
    expect(after).toBe(before);
    expect(after.getAttribute('data-instance')).toBe(instance);
  });

  it('still redirects a signed in user once the call settles', () => {
    const { stub } = mountGuard(<GuestRoute />, 'signed-out', '/guest');
    act(() => stub.patch({ status: 'loading' }));
    act(() => stub.moveTo({ user: mockUser }));
    expect(screen.getByText('home')).toBeInTheDocument();
  });
});

describe('EmailVerifiedRoute', () => {
  it('renders the outlet for a verified user', () => {
    mountGuard(<EmailVerifiedRoute />, { user: mockUser });
    expect(screen.getByText('private')).toBeInTheDocument();
  });

  it('redirects an unverified user to the verify page', () => {
    mountGuard(<EmailVerifiedRoute />, {
      user: { ...mockUser, email_verified: false },
    });
    expect(screen.getByText('verify page')).toBeInTheDocument();
  });

  it('redirects a signed out user to login', () => {
    mountGuard(<EmailVerifiedRoute />, 'signed-out');
    expect(screen.getByText('login page')).toBeInTheDocument();
  });

  it('keeps the page mounted when a later call goes back to loading', () => {
    const { stub } = mountGuard(<EmailVerifiedRoute />, { user: mockUser });
    const before = screen.getByTestId('counted');

    act(() => stub.patch({ status: 'loading' }));

    expect(screen.queryByRole('status', { name: 'Loading' })).toBeNull();
    expect(screen.getByTestId('counted')).toBe(before);
  });
});
