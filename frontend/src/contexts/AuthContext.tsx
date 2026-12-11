import type { ReactNode } from 'react';
import type React from 'react';
import { getIdentityClient } from '../api/identityClient';
import { TypedAuthProvider } from '../hooks/useAuth';

/**
 * Mounts the `@webbpulse/auth` provider, which spends the refresh cookie on
 * mount. Renders children bare when the identity client could not be built, so
 * a deployment with no identity origin still paints.
 *
 * @returns The auth provider wrapping `children`, or `children` alone.
 */
export const AuthProvider: React.FC<{ children: ReactNode }> = ({
  children,
}) => {
  const client = getIdentityClient();

  if (client === null) {
    return <>{children}</>;
  }

  return <TypedAuthProvider client={client}>{children}</TypedAuthProvider>;
};
