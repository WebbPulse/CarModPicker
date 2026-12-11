import { ErrorBoundary, type ErrorFallbackProps } from '@webbpulse/app-shell';
import type { ErrorInfo, ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

import { Button, Spinner } from '@webbpulse/ui';

/**
 * The four route groups the app wraps in their own error boundaries.
 */
export type RouteGroupName = 'admin' | 'authentication' | 'builder' | 'public';

interface FallbackProps extends ErrorFallbackProps {
  groupName: RouteGroupName;
}

/**
 * The contained fallback for one route group, with Retry and Go Home, or a
 * spinner while a reload for a stale chunk is on its way.
 *
 * @param props - The group, the caught error and how to recover from it.
 * @returns The fallback section.
 */
export function RouteGroupFallback({
  groupName,
  error,
  retry,
  reloading,
}: FallbackProps): ReactNode {
  const navigate = useNavigate();
  const handleGoHome = () => {
    void navigate('/');
  };
  if (reloading) {
    return (
      <section
        data-route-group={groupName}
        className="container mx-auto px-4 py-16"
      >
        <Spinner
          size="lg"
          label="Loading the latest version..."
          showLabel
          className="flex flex-col justify-center"
        />
      </section>
    );
  }
  return (
    <section
      data-route-group={groupName}
      className="container mx-auto px-4 py-16"
    >
      <div className="mx-auto max-w-lg p-8 bg-card/50 rounded-xl text-foreground">
        <h2 className="text-2xl font-semibold text-foreground mb-3">
          Something went wrong in the {groupName} section
        </h2>
        <p className="text-sm text-muted-foreground mb-6">
          {error instanceof Error ? error.message : 'Unknown error'}
        </p>
        <div className="flex gap-3">
          <Button type="button" onClick={retry}>
            Retry
          </Button>
          <Button type="button" variant="secondary" onClick={handleGoHome}>
            Go Home
          </Button>
        </div>
      </div>
    </section>
  );
}

interface Props {
  groupName: RouteGroupName;
  children: ReactNode;
}

/**
 * Wraps one route group in the shared `@webbpulse/app-shell` error boundary so
 * a throw inside it does not blank the app. Navigating to another path clears
 * the error, and a stale chunk reloads the page once.
 *
 * @param props - The group's name and the routes it guards.
 * @returns The children, or the group's fallback after they throw.
 */
export function RouteGroupBoundary({ groupName, children }: Props): ReactNode {
  const { pathname } = useLocation();
  const handleError = (error: unknown, errorInfo: ErrorInfo) => {
    console.error(
      `RouteGroupBoundary (${groupName}) caught an error:`,
      error,
      errorInfo
    );
  };
  return (
    <ErrorBoundary
      resetKey={pathname}
      onError={handleError}
      fallback={(fallbackProps) => (
        <RouteGroupFallback groupName={groupName} {...fallbackProps} />
      )}
    >
      {children}
    </ErrorBoundary>
  );
}

export default RouteGroupBoundary;
