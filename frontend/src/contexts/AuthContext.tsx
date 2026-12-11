import type { ReactNode } from 'react';
import type React from 'react';
import {
  AuthProvider as PackageAuthProvider,
  type AnyAuthClient,
} from '@webbpulse/auth/react';
import { getIdentityClient } from '../api/identityClient';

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

  return (
    // eslint-disable-next-line @typescript-eslint/consistent-type-assertions -- AuthClient is invariant in its user type and @webbpulse/auth offers no widening helper
    <PackageAuthProvider client={client as unknown as AnyAuthClient}>
      {children}
    </PackageAuthProvider>
  );
};
