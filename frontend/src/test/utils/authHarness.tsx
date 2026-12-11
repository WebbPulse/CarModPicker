/**
 * Renders a tree inside the real session providers, over a stub `AuthClient`.
 * Tests state a session rather than a context value, so they exercise the same
 * `@webbpulse/auth` store the application runs on.
 */

import type { ReactNode } from 'react';
import type { AuthClient, AuthState, AuthStatus } from '@webbpulse/auth';
import { vi, type Mock } from 'vitest';
import { TypedAuthProvider } from '../../hooks/useAuth';
import type { UserRead } from '../../types/Api';

/** A stub auth client whose state a test drives directly. */
export interface StubAuthClient {
  /** Passed to the typed provider in place of a real client. */
  client: AuthClient<UserRead>;
  /**
   * Replaces the state and notifies every subscriber, as the real store does,
   * latching `settled` on the first settled status the way `AuthClient` does.
   */
  setState: (patch: Partial<AuthState<UserRead>>) => void;
  /** Moves the store to `anonymous`, as a failed refresh or a logout does. */
  endSession: () => void;
  /** The password leg `useSignInFlow` calls. Rejects until a test stubs it. */
  login: Mock<AuthClient<UserRead>['login']>;
  /** The TOTP leg `useSignInFlow` calls. Rejects until a test stubs it. */
  completeTotp: Mock<AuthClient<UserRead>['completeTotp']>;
}

/**
 * Builds a stub `AuthClient` carrying the store surface of `getState` and
 * `subscribe`, plus `setUser`, `reloadUser` and `logout` as spies that move the
 * store the way the real client does, and the two sign-in legs as spies a test
 * stubs per call. `useAuth` binds each client method lazily
 * on first read, so any other method throws only when a test reads it.
 */
export function createStubAuthClient(
  initial: Partial<AuthState<UserRead>> = {}
): StubAuthClient {
  const latch = (next: AuthState<UserRead>): AuthState<UserRead> =>
    next.settled ||
    !(next.status === 'authenticated' || next.status === 'anonymous')
      ? next
      : { ...next, settled: true };

  let state: AuthState<UserRead> = latch({
    status: 'unknown',
    user: null,
    hasAccessToken: false,
    error: null,
    sessionEnded: null,
    pendingMfa: null,
    settled: false,
    ...initial,
  });
  const listeners = new Set<(next: AuthState<UserRead>) => void>();

  const setState = (patch: Partial<AuthState<UserRead>>): void => {
    state = latch({ ...state, ...patch });
    for (const listener of [...listeners]) listener(state);
  };

  const endSession = (): void =>
    setState({
      status: 'anonymous',
      user: null,
      hasAccessToken: false,
      pendingMfa: null,
    });

  const login = vi.fn<AuthClient<UserRead>['login']>(() =>
    Promise.reject(new Error('login is not stubbed'))
  );
  const completeTotp = vi.fn<AuthClient<UserRead>['completeTotp']>(() =>
    Promise.reject(new Error('completeTotp is not stubbed'))
  );

  const client = {
    getState: () => state,
    login,
    completeTotp,
    subscribe: (listener: (next: AuthState<UserRead>) => void) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    setUser: vi.fn((user: UserRead | null) => setState({ user })),
    reloadUser: vi.fn(() => Promise.resolve(state.user)),
    logout: vi.fn(() => {
      endSession();
      return Promise.resolve();
    }),
  } as unknown as AuthClient<UserRead>;

  return { client, setState, endSession, login, completeTotp };
}

/** A session a test wants rendered, as the two fields a guard reads. */
export interface HarnessSession {
  status?: AuthStatus;
  user?: UserRead | null;
}

/**
 * Wraps children in the typed provider over the stub, so `useAuth` resolves
 * exactly as it does in the application.
 */
export function renderAuthHarness(stub: StubAuthClient) {
  return ({ children }: { children: ReactNode }) => (
    <TypedAuthProvider client={stub.client} initializeOnMount={false}>
      {children}
    </TypedAuthProvider>
  );
}

/**
 * The common case: a stub client already in the given session plus the wrapper
 * that mounts it. Returns both, so a test can flip the session mid render.
 */
export function authHarness(session: HarnessSession = {}) {
  const status: AuthStatus = session.status ?? 'anonymous';
  const stub = createStubAuthClient({
    status,
    user: session.user ?? null,
    hasAccessToken: status === 'authenticated',
  });
  return { stub, Wrapper: renderAuthHarness(stub) };
}
