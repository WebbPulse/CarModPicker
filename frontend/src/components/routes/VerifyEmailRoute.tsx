/**
 * The auth gate for `/verify-email`, which serves two flows. With a `?token=`
 * it renders the page directly, so a mailed link is never bounced through login
 * and stripped of its single use token; without one it delegates to ProtectedRoute.
 */
import type React from 'react';
import { Outlet } from 'react-router-dom';
import { LINK_TOKEN_PARAM } from '@webbpulse/auth';
import { useLinkSearch } from '../../lib/linkQuery';
import ProtectedRoute from './ProtectedRoute';

/**
 * Picks the gate for /verify-email on the presence of a `?token=`.
 *
 * @returns The child routes when a token is present, otherwise the protected
 *   route gate.
 */
const VerifyEmailRoute: React.FC = () => {
  const token = new URLSearchParams(useLinkSearch()).get(LINK_TOKEN_PARAM);
  if (token !== null && token !== '') {
    return <Outlet />;
  }
  return <ProtectedRoute />;
};

export default VerifyEmailRoute;
