/**
 * Loads Google's sign in script, except where the address can hold a link token.
 */

import { GoogleOAuthProvider } from '@react-oauth/google';
import { useLocation } from 'react-router-dom';
import { GOOGLE_CLIENT_ID } from '../../config/google';
import { mayHoldLinkToken } from '../../lib/linkQuery';

/**
 * Mounts Google's provider beside the app rather than around it, so moving
 * between a token page and any other page never remounts the app.
 *
 * @returns The script loader, or null on a page the script must not see.
 */
function GoogleSignInScript() {
  const { pathname, search } = useLocation();
  if (mayHoldLinkToken(pathname, search)) return null;
  return (
    <GoogleOAuthProvider clientId={GOOGLE_CLIENT_ID}>
      {null}
    </GoogleOAuthProvider>
  );
}

export default GoogleSignInScript;
