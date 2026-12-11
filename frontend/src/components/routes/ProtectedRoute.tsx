import type React from 'react';
import { RequireAuth } from '@webbpulse/auth/react-router';
import { Spinner } from '@webbpulse/ui';

/**
 * Guards routes that need a signed-in user, redirecting to login otherwise.
 * The package guard holds the page mounted through token calls made from
 * inside the route, so neither branch fires mid-request.
 *
 * @returns The child routes, a spinner while loading, or a redirect to login.
 */
const ProtectedRoute: React.FC = () => (
  <RequireAuth
    fallback={<Spinner className="flex justify-center" />}
    signInPath="/login"
  />
);

export default ProtectedRoute;
