import type React from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { RequireAuth } from '@webbpulse/auth/react-router';
import { Spinner } from '@webbpulse/ui';

/**
 * Guards routes that need a signed-in user with a verified email address,
 * sending an unverified account to the verify-your-email page.
 *
 * @returns The child routes, a spinner while loading, a redirect to login, or
 *   a redirect to the verify-your-email notice.
 */
const EmailVerifiedRoute: React.FC = () => {
  const location = useLocation();
  return (
    <RequireAuth
      fallback={<Spinner className="flex justify-center" />}
      signInPath="/login"
      requireVerifiedEmail
      unverified={
        <Navigate
          to="/verify-email"
          state={{
            from: location,
            message: 'Please verify your email to access this page.',
          }}
          replace
        />
      }
    />
  );
};

export default EmailVerifiedRoute;
