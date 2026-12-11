import type React from 'react';
import { RequireGuest } from '@webbpulse/auth/react-router';
import { Spinner } from '@webbpulse/ui';
import { identityOrigin } from '../../api/identityClient';

/**
 * Guards routes meant for signed-out users, honouring a same-origin returnTo.
 * The package guard keeps the page mounted while a sign in is in flight, which
 * is what carries an MFA challenge from the first leg to the second.
 *
 * @returns The child routes, a spinner while loading, or a redirect away.
 */
const GuestRoute: React.FC = () => (
  <RequireGuest
    fallback={<Spinner className="flex justify-center" />}
    home="/"
    signInPath="/login"
    identityOrigin={identityOrigin()}
  />
);

export default GuestRoute;
