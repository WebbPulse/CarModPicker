import { ErrorBoundary, type ErrorFallbackProps } from '@webbpulse/app-shell';
import type { ErrorInfo, ReactNode } from 'react';

import { Spinner } from '@webbpulse/ui';

interface Props {
  children: ReactNode;
}

/**
 * The app-root fallback: a full-screen message with a reload button, or a
 * spinner while a reload for a stale chunk is already on its way. It sits
 * above the router, so it uses the plain boundary rather than the route one,
 * and like the route fallback it never shows the thrown value's text.
 *
 * @param props - Whether a chunk reload is in flight.
 * @returns The fallback screen.
 */
export function AppErrorFallback({ reloading }: ErrorFallbackProps): ReactNode {
  if (reloading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background">
        <Spinner
          size="lg"
          label="Loading the latest version..."
          showLabel
          className="flex flex-col justify-center"
        />
      </div>
    );
  }
  return (
    <div className="min-h-screen flex items-center justify-center bg-background">
      <div className="text-center p-8">
        <h1 className="text-4xl font-bold text-red-400 mb-4">
          Something went wrong
        </h1>
        <p className="text-foreground mb-4">An unexpected error occurred</p>
        <button
          type="button"
          onClick={() => window.location.reload()}
          className="px-4 py-2 bg-primary text-white rounded hover:bg-primary/80"
        >
          Reload Page
        </button>
      </div>
    </div>
  );
}

/**
 * Logs an error the app-root boundary caught, with its component stack.
 *
 * @param error - The value that was thrown.
 * @param info - React's component stack for the throw.
 */
function logRootError(error: unknown, info: ErrorInfo): void {
  console.error('ErrorBoundary caught an error:', error, info);
}

/**
 * The app-root error boundary: the shared `@webbpulse/app-shell` boundary,
 * which reloads once for a stale chunk, drawn with CAR's fallback.
 *
 * @param props - The tree to guard.
 * @returns The children, or the fallback after they throw.
 */
function AppErrorBoundary({ children }: Props): ReactNode {
  return (
    <ErrorBoundary fallback={AppErrorFallback} onError={logRootError}>
      {children}
    </ErrorBoundary>
  );
}

export default AppErrorBoundary;
