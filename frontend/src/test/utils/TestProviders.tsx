/**
 * Test-only providers that supply routing and a mocked auth state.
 */

import type React from 'react';
import { BrowserRouter } from 'react-router-dom';
import { vi } from 'vitest';
import type { UserRead } from '../../types/Api';
import { mockUseAuth } from './test-mocks';

interface TestProvidersProps {
  children: React.ReactNode;
  initialAuthState?: {
    isAuthenticated: boolean;
    user?: UserRead | null;
    isLoading?: boolean;
  };
}

const defaultAuthState = {
  isAuthenticated: false,
  isLoading: false,
  user: null,
};

/** Wraps children in routing and a mocked auth state for tests. */
export const TestProviders: React.FC<TestProvidersProps> = ({
  children,
  initialAuthState = defaultAuthState,
}) => {
  mockUseAuth.mockReturnValue({
    isAuthenticated: initialAuthState.isAuthenticated,
    user: initialAuthState.user,
    isLoading: initialAuthState.isLoading,
    setUser: vi.fn(),
    logout: vi.fn(),
    reloadUser: vi.fn(),
  });

  return <BrowserRouter>{children}</BrowserRouter>;
};
