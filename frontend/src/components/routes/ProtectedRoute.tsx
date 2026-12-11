import type React from 'react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../../hooks/useAuth';
import { Spinner } from '@webbpulse/ui';

/**
 * Guards routes that need a signed-in user, redirecting to login otherwise.
 * `isLoading` is true only until the session first settles, so a token call made
 * from inside the route keeps the page mounted, and `isAuthenticated` stays true
 * for the duration of such a call, so neither branch fires mid-request.
 *
 * @returns The child routes, a spinner while loading, or a redirect to login.
 */
const ProtectedRoute: React.FC = () => {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return <Spinner className="flex justify-center" />;
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return <Outlet />;
};

export default ProtectedRoute;
