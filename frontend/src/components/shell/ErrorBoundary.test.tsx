import '@testing-library/jest-dom';
import { render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MockInstance } from 'vitest';

/**
 * Covers the app-root ErrorBoundary: the styled fallback replaces the children
 * tree on a throw, the error is logged with its component stack, and a chunk
 * reload in flight draws a spinner instead of the error.
 */

import ErrorBoundary, { AppErrorFallback } from './ErrorBoundary';

function Thrower(): ReactNode {
  throw new Error('boom');
}

function Safe(): ReactNode {
  return <div>all good</div>;
}

describe('ErrorBoundary', () => {
  let errorSpy: MockInstance<typeof console.error>;

  beforeEach(() => {
    errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    errorSpy.mockRestore();
  });

  it('renders children when no error is thrown', () => {
    render(
      <ErrorBoundary>
        <Safe />
      </ErrorBoundary>
    );

    expect(screen.getByText('all good')).toBeInTheDocument();
    expect(errorSpy).not.toHaveBeenCalled();
  });

  it('renders fallback UI and logs the error when a child throws', () => {
    render(
      <ErrorBoundary>
        <Thrower />
      </ErrorBoundary>
    );

    const logged = errorSpy.mock.calls.find(
      (call) => call[0] === 'ErrorBoundary caught an error:'
    );
    expect(logged).toBeDefined();
    const error: unknown = logged?.[1];
    const info: unknown = logged?.[2];
    expect(error).toBeInstanceOf(Error);
    expect(error instanceof Error ? error.message : null).toBe('boom');
    expect(info).toHaveProperty('componentStack');

    expect(screen.getByText('Something went wrong')).toBeInTheDocument();
    expect(screen.queryByText('boom')).toBeNull();
    expect(
      screen.getByText('An unexpected error occurred')
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /reload page/i })
    ).toBeInTheDocument();
  });
});

describe('AppErrorFallback', () => {
  it('shows a generic message for a thrown non-Error value', () => {
    render(
      <AppErrorFallback
        error="not an error"
        retry={vi.fn()}
        isChunkError={false}
        reloading={false}
      />
    );

    expect(
      screen.getByText('An unexpected error occurred')
    ).toBeInTheDocument();
  });

  it('draws a loading screen while a chunk reload is on its way', () => {
    render(
      <AppErrorFallback
        error={new Error('Failed to fetch dynamically imported module')}
        retry={vi.fn()}
        isChunkError
        reloading
      />
    );

    expect(
      screen.getByText('Loading the latest version...')
    ).toBeInTheDocument();
    expect(screen.queryByText('Something went wrong')).toBeNull();
  });
});
