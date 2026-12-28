/**
 * Web sign in handoff for the Chrome extension in identity mode.
 *
 * The refresh token stays an httpOnly cookie on this origin; only a single use
 * code crosses to the extension, in the fragment. The shared client checks the
 * redirect target against `VITE_ALLOWED_EXTENSION_IDS` before minting, so this
 * page cannot become an open redirect, and binds the code to the extension's
 * PKCE challenge, so only the extension holding the verifier can spend it.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  FaCheckCircle,
  FaExclamationTriangle,
  FaPuzzlePiece,
} from 'react-icons/fa';
import { Navigate, useLocation } from 'react-router-dom';
import {
  EXTENSION_HANDOFF_PARAMS,
  type ExtensionHandoffMintOutcome,
} from '@webbpulse/auth';
import { Alert, AlertDescription } from '../../components/ui/alert';
import { Spinner } from '@webbpulse/ui';
import { useAuth } from '../../hooks/useAuth';
import { useLinkSearch } from '../../lib/linkQuery';
import { getIdentityClient } from '../../api/identityClient';

type State =
  | { kind: 'working' }
  | { kind: 'refused'; message: string }
  | { kind: 'coming-soon' }
  | { kind: 'handing-off'; callbackUrl: string };

const UNREACHABLE_MESSAGE =
  'Could not reach the sign in service. Please try again.';

/**
 * The page state a mint outcome lands on.
 *
 * @param outcome - What the shared client answered.
 * @returns The state to show.
 */
function stateForOutcome(outcome: ExtensionHandoffMintOutcome): State {
  if (outcome.ok) {
    return { kind: 'handing-off', callbackUrl: outcome.callbackUrl };
  }
  switch (outcome.reason) {
    case 'unavailable':
      return { kind: 'coming-soon' };
    case 'scheme-not-allowed':
      return {
        kind: 'refused',
        message:
          'That extension is not recognised. For your safety, nothing was handed over.',
      };
    case 'invalid-request':
      return {
        kind: 'refused',
        message:
          'This version of the extension is out of date. Update it and try signing in again.',
      };
    case 'rate-limited':
      return {
        kind: 'refused',
        message: 'Too many sign in attempts. Wait a moment and try again.',
      };
    case 'not-authenticated':
      return {
        kind: 'refused',
        message: 'The sign in service refused the handoff.',
      };
  }
}

/**
 * Signs the user in and hands the extension a single use code through the
 * shared `@webbpulse/auth` extension handoff.
 *
 * @returns The extension handoff page.
 */
function ExtensionHandoff() {
  const { pathname } = useLocation();
  const search = useLinkSearch();
  const searchParams = new URLSearchParams(search);
  const { isAuthenticated, isLoading } = useAuth();
  const [state, setState] = useState<State>({ kind: 'working' });
  const attempted = useRef(false);

  const redirectUri =
    searchParams.get(EXTENSION_HANDOFF_PARAMS.redirectUri) ?? '';
  const extensionState = searchParams.get(EXTENSION_HANDOFF_PARAMS.state) ?? '';
  const codeChallenge =
    searchParams.get(EXTENSION_HANDOFF_PARAMS.challenge) ?? '';

  const run = useCallback(async () => {
    const identity = getIdentityClient();
    if (identity === null) {
      setState({
        kind: 'refused',
        message: 'Sign in is not available in this deployment.',
      });
      return;
    }
    let next: State;
    try {
      next = stateForOutcome(
        await identity.mintExtensionHandoff({
          codeChallenge,
          redirectUri,
          state: extensionState,
        })
      );
    } catch {
      next = { kind: 'refused', message: UNREACHABLE_MESSAGE };
    }
    setState(next);
    if (next.kind === 'handing-off') {
      globalThis.location.replace(next.callbackUrl);
    }
  }, [redirectUri, extensionState, codeChallenge]);

  useEffect(() => {
    if (attempted.current) return;
    if (isLoading || !isAuthenticated) return;
    attempted.current = true;
    void run();
  }, [isLoading, isAuthenticated, run]);

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner className="flex justify-center" />
      </div>
    );
  }

  if (!isAuthenticated) {
    const returnTo = `${pathname}${search}`;
    return (
      <Navigate
        to={`/login?returnTo=${encodeURIComponent(returnTo)}`}
        replace
      />
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-md rounded-2xl border border-white/10 bg-white/5 p-8 text-center">
        <div className="mb-4 flex justify-center">
          <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-primary">
            <FaPuzzlePiece className="text-2xl text-primary-foreground" />
          </div>
        </div>
        <h1 className="mb-2 text-2xl font-bold text-white">
          Connect the CarModPicker extension
        </h1>

        {state.kind === 'working' && (
          <div className="flex flex-col items-center gap-3">
            <Spinner className="flex justify-center" />
            <p className="text-muted-foreground">Completing sign in…</p>
          </div>
        )}

        {state.kind === 'handing-off' && (
          <div className="flex flex-col items-center gap-3">
            <FaCheckCircle className="text-3xl text-green-400" />
            <p className="text-muted-foreground">
              Signed in. Returning to the extension…
            </p>
          </div>
        )}

        {state.kind === 'coming-soon' && (
          <Alert>
            <AlertDescription>
              Signing the extension in from the web is not switched on in this
              deployment yet. You are signed in here, and the extension will be
              able to use it as soon as the service supports the handoff.
            </AlertDescription>
          </Alert>
        )}

        {state.kind === 'refused' && (
          <Alert variant="destructive">
            <AlertDescription>
              <span className="mr-2 inline-block align-middle">
                <FaExclamationTriangle />
              </span>
              {state.message}
            </AlertDescription>
          </Alert>
        )}
      </div>
    </div>
  );
}

export default ExtensionHandoff;
