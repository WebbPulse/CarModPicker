/**
 * Global vitest setup. Registers jest-dom matchers and stubs the api client so a
 * test that forgets to mock it cannot reach the network.
 */

import '@testing-library/jest-dom';
import { cleanup } from '@testing-library/react';
import { ApiError, clearSharedReads } from '@webbpulse/api-client';
import { clearPolledQueryCache } from '@webbpulse/api-client/react';
import { vi, beforeAll, afterAll, afterEach } from 'vitest';

const mockApiClient = {
  get: vi.fn().mockResolvedValue({ data: null }),
  post: vi.fn().mockResolvedValue({ data: null }),
  put: vi.fn().mockResolvedValue({ data: null }),
  delete: vi.fn().mockResolvedValue({ data: null }),
  patch: vi.fn().mockResolvedValue({ data: null }),
};

vi.mock('../api/client', () => ({
  default: mockApiClient,
  apiClient: mockApiClient,
  setStoredToken: vi.fn(),
  getStoredToken: vi.fn(() => null),
  removeStoredToken: vi.fn(),
  isApiErrorWithStatus: (error: unknown): error is ApiError =>
    error instanceof ApiError,
}));

const originalError = console.error;
const originalWarn = console.warn;

beforeAll(() => {
  console.error = (...args: unknown[]) => {
    if (
      typeof args[0] === 'string' &&
      args[0].includes('Warning: ReactDOM.render is no longer supported')
    ) {
      return;
    }
    originalError.call(console, ...args);
  };

  console.warn = (...args: unknown[]) => {
    if (
      typeof args[0] === 'string' &&
      (args[0].includes('Warning: componentWillReceiveProps') ||
        args[0].includes('Warning: componentWillUpdate'))
    ) {
      return;
    }
    originalWarn.call(console, ...args);
  };
});

afterEach(() => {
  cleanup();
  clearPolledQueryCache();
  clearSharedReads();
});

afterAll(() => {
  console.error = originalError;
  console.warn = originalWarn;
});
