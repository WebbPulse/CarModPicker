import {
  DEFAULT_ROUTE_ERROR_COPY,
  RouteErrorBoundary,
  type RouteErrorFallbackProps,
  type RouteErrorKind,
} from '@webbpulse/app-shell/react-router';
import type { ErrorInfo, ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';

import { Button, Spinner } from '@webbpulse/ui';

/**
 * The four route groups the app wraps in their own error boundaries.
 */
export type RouteGroupName = 'admin' | 'authentication' | 'builder' | 'public';

interface FallbackProps extends RouteErrorFallbackProps {
  groupName: RouteGroupName;
}

/**
 * The sentence under the heading for each kind of route error. Taken from the
 * shared copy so the thrown value's own text never reaches the page.
 */
const BODY_FOR_KIND: Record<RouteErrorKind, string> = {
  'not-found': DEFAULT_ROUTE_ERROR_COPY.notFound.body,
  response: DEFAULT_ROUTE_ERROR_COPY.response.body,
  chunk: DEFAULT_ROUTE_ERROR_COPY.chunk.body,
  error: DEFAULT_ROUTE_ERROR_COPY.error.body,
};

/**
 * The contained fallback for one route group, with Retry and Go Home, or a
 * spinner while a reload for a stale chunk is on its way.
 *
 * @param props - The group, what kind of error was caught and how to recover.
 * @returns The fallback section.
 */
export function RouteGroupFallback({
  groupName,
  kind,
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
          {BODY_FOR_KIND[kind]}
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
 * Wraps one route group in the shared `@webbpulse/app-shell` route boundary so
 * a throw inside it does not blank the app. Navigating to another path clears
 * the error, a stale chunk reloads the page once, and the fallback is handed
 * only the error's kind, never its message.
 *
 * @param props - The group's name and the routes it guards.
 * @returns The children, or the group's fallback after they throw.
 */
export function RouteGroupBoundary({ groupName, children }: Props): ReactNode {
  const handleError = (error: unknown, errorInfo: ErrorInfo) => {
    console.error(
      `RouteGroupBoundary (${groupName}) caught an error:`,
      error,
      errorInfo
    );
  };
  return (
    <RouteErrorBoundary
      onError={handleError}
      fallback={(fallbackProps) => (
        <RouteGroupFallback groupName={groupName} {...fallbackProps} />
      )}
    >
      {children}
    </RouteErrorBoundary>
  );
}

export default RouteGroupBoundary;
