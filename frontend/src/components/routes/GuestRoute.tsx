import type React from 'react';
import { isSafeReturnPath } from '@webbpulse/auth';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../../hooks/useAuth';
import { Spinner } from '@webbpulse/ui';

/**
 * Guards routes meant for signed-out users, honouring a same-origin returnTo.
 * `isLoading` is true only until the session first settles, so a sign in already
 * in flight keeps the page mounted and holds its state, which is what carries an
 * MFA challenge from the first leg to the second.
 *
 * @returns The child routes, a spinner while loading, or a redirect away.
 */
const GuestRoute: React.FC = () => {
  const { isAuthenticated, isLoading, isBusy } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return <Spinner className="flex justify-center" />;
  }

  if (isAuthenticated && !isBusy) {
    const params = new URLSearchParams(location.search);
    const returnTo = params.get('returnTo');
    if (isSafeReturnPath(returnTo)) {
      return <Navigate to={returnTo} replace />;
    }
    return <Navigate to="/" state={{ from: location }} replace />;
  }

  return <Outlet />;
};

export default GuestRoute;
