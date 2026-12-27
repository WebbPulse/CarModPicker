import { fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { MockInstance } from 'vitest';

import { RouteGroupBoundary, RouteGroupFallback } from './RouteGroupBoundary';

/**
 * Covers RouteGroupBoundary: containment, the Retry / Go Home fallback, and
 * the data-route-group attribute other tests query, clearing the error on
 * navigation, and the spinner drawn while a chunk reload is on its way.
 */

function Thrower(): ReactNode {
  throw new Error('kaboom');
}

function Safe(): ReactNode {
  return <div>safe content</div>;
}

describe('RouteGroupBoundary', () => {
  let errorSpy: MockInstance<typeof console.error>;

  beforeEach(() => {
    errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    errorSpy.mockRestore();
  });

  it('renders children when no error is thrown', () => {
    render(
      <MemoryRouter>
        <RouteGroupBoundary groupName="admin">
          <Safe />
        </RouteGroupBoundary>
      </MemoryRouter>
    );
    expect(screen.getByText('safe content')).toBeInTheDocument();
    expect(document.querySelector('[data-route-group]')).toBeNull();
  });

  it('renders the fallback when a child throws', () => {
    render(
      <MemoryRouter>
        <RouteGroupBoundary groupName="builder">
          <Thrower />
        </RouteGroupBoundary>
      </MemoryRouter>
    );
    const section = document.querySelector('[data-route-group="builder"]');
    expect(section).not.toBeNull();
    expect(
      screen.getByText(/something went wrong in the builder section/i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/kaboom/)).toBeNull();
    expect(
      screen.getByText(
        'This page failed to load. Try again, or go to another page.'
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /go home/i })
    ).toBeInTheDocument();
  });

  it('Retry button clears the error and re-renders non-throwing children', () => {
    let shouldThrow = true;
    function ConditionalThrower(): ReactNode {
      if (shouldThrow) throw new Error('boom');
      return <div>recovered</div>;
    }

    render(
      <MemoryRouter>
        <RouteGroupBoundary groupName="public">
          <ConditionalThrower />
        </RouteGroupBoundary>
      </MemoryRouter>
    );
    expect(
      document.querySelector('[data-route-group="public"]')
    ).not.toBeNull();

    shouldThrow = false;
    fireEvent.click(screen.getByRole('button', { name: /retry/i }));
    expect(screen.getByText('recovered')).toBeInTheDocument();
  });

  it('clears the error when the path changes', () => {
    render(
      <MemoryRouter initialEntries={['/broken']}>
        <Link to="/elsewhere">leave</Link>
        <RouteGroupBoundary groupName="public">
          <Routes>
            <Route path="/broken" element={<Thrower />} />
            <Route path="/elsewhere" element={<Safe />} />
          </Routes>
        </RouteGroupBoundary>
      </MemoryRouter>
    );
    expect(
      document.querySelector('[data-route-group="public"]')
    ).not.toBeNull();

    fireEvent.click(screen.getByRole('link', { name: 'leave' }));

    expect(screen.getByText('safe content')).toBeInTheDocument();
    expect(document.querySelector('[data-route-group]')).toBeNull();
  });

  it('draws a spinner instead of the error while a chunk reload is on its way', () => {
    render(
      <MemoryRouter>
        <RouteGroupFallback
          groupName="builder"
          kind="chunk"
          status={undefined}
          error={new Error('stale chunk')}
          retry={vi.fn()}
          reloading
        />
      </MemoryRouter>
    );
    expect(
      document.querySelector('[data-route-group="builder"]')
    ).not.toBeNull();
    expect(
      screen.getByText('Loading the latest version...')
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /retry/i })).toBeNull();
  });
});
