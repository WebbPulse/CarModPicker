/**
 * Tests for useAuth, the thin wrapper over `@webbpulse/auth/react`.
 */

import { act, renderHook } from '@testing-library/react';
import {
  createAuthWrapper,
  createStubAuthClient,
  type StubAuthSession,
} from '@webbpulse/auth/testing';
import { describe, expect, it, vi } from 'vitest';
import { TypedAuthProvider, useAuth } from './useAuth';
import { mockUser } from '../test/mocks/api';
import type { UserRead } from '../types/Api';

/**
 * Builds a stub client in a session and the typed provider wrapper over it.
 *
 * @param session - The session the stub starts in.
 * @returns The stub and its wrapper.
 */
function stubSession(session: StubAuthSession<UserRead>) {
  const stub = createStubAuthClient(session);
  return {
    stub,
    Wrapper: createAuthWrapper(stub, { provider: TypedAuthProvider }),
  };
}

describe('useAuth', () => {
  it('returns unauthenticated state for an anonymous store', () => {
    const { Wrapper } = stubSession('signed-out');
    const { result } = renderHook(() => useAuth(), { wrapper: Wrapper });

    expect(result.current.isAuthenticated).toBe(false);
    expect(result.current.user).toBeNull();
    expect(result.current.isLoading).toBe(false);
  });

  it('returns the authenticated user from the store', () => {
    const { Wrapper } = stubSession({ user: mockUser });
    const { result } = renderHook(() => useAuth(), { wrapper: Wrapper });

    expect(result.current.isAuthenticated).toBe(true);
    expect(result.current.user).toEqual(mockUser);
    expect(result.current.isLoading).toBe(false);
  });

  it('reports isLoading while a session call is in flight', () => {
    const { Wrapper } = stubSession('loading');
    const { result } = renderHook(() => useAuth(), { wrapper: Wrapper });

    expect(result.current.isLoading).toBe(true);
    expect(result.current.isAuthenticated).toBe(false);
    expect(result.current.user).toBeNull();
  });

  it('reports isLoading before the first refresh settles', () => {
    const { stub, Wrapper } = stubSession('loading');
    stub.patch({ status: 'unknown' });
    const { result } = renderHook(() => useAuth(), { wrapper: Wrapper });

    expect(result.current.isLoading).toBe(true);
    expect(result.current.isAuthenticated).toBe(false);
  });

  it('reads the user straight from the store, with no overlay', () => {
    const { stub, Wrapper } = stubSession({ user: mockUser });
    const { result } = renderHook(() => useAuth(), { wrapper: Wrapper });

    expect(result.current.user?.username).toBe(mockUser.username);

    act(() => {
      stub.patch({ user: { ...mockUser, username: 'renamed' } });
    });

    expect(result.current.user?.username).toBe('renamed');
  });

  it('throws when used outside of an AuthProvider', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    expect(() => renderHook(() => useAuth())).toThrow(
      /must be used within an AuthProvider/
    );
    spy.mockRestore();
  });

  it('exposes setUser/logout/reloadUser callables', () => {
    const { Wrapper } = stubSession({ user: mockUser });
    const { result } = renderHook(() => useAuth(), { wrapper: Wrapper });

    expect(typeof result.current.setUser).toBe('function');
    expect(typeof result.current.logout).toBe('function');
    expect(typeof result.current.reloadUser).toBe('function');
  });
});
