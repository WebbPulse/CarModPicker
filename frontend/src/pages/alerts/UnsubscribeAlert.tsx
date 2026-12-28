/**
 * Confirm page for a mailed price alert unsubscribe link, at `/alerts/unsubscribe`.
 *
 * Opening the link changes nothing, so a mail link scanner cannot turn an alert
 * off; only the button does. The token arrives in the fragment, which index.html
 * moves into the history state before any other script runs. A fragment that
 * still holds it, after a navigation inside the app, is moved there here.
 */
import { useEffect, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { usePolledQuery } from '@webbpulse/api-client/react';
import { Button, Spinner } from '@webbpulse/ui';
import { isApiErrorWithStatus } from '../../api/client';
import { partPriceAlertsApi } from '../../api/part_price_alerts';
import { REFERENCE_INTERVAL_MS } from '../../api/queryKeys';
import AuthCard from '../../components/auth/AuthCard';
import AuthRedirectLink from '../../components/auth/AuthRedirectLink';
import { ConfirmationAlert, ErrorAlert } from '../../components/ui/alert';
import { useLinkHash, withoutLinkTokens } from '../../lib/linkQuery';

/** The sentence shown once the alert is off. */
const UNSUBSCRIBED = 'Unsubscribed';

/** The sentence shown when the link is missing its token, expired or refused. */
const INVALID = 'Invalid or expired link';

/** The sentence shown when the request never got a usable answer. */
const UNREACHABLE =
  'Could not reach the server. Check your connection and try again.';

/** How far the visitor's own confirm request has got. */
type ConfirmState = 'idle' | 'submitting' | 'failed' | 'done' | 'refused';

/**
 * Tells whether the server refused the token, as opposed to failing to answer.
 *
 * @param error - The thrown value.
 * @returns True for a 400.
 */
const isRefusal = (error: unknown): boolean =>
  isApiErrorWithStatus(error) && error.status === 400;

/**
 * Names the alert a mailed link turns off and turns it off on request.
 *
 * @returns The unsubscribe confirm page.
 */
function UnsubscribeAlert() {
  const { hash, pathname, search } = useLocation();
  const linkHash = useLinkHash();
  const navigate = useNavigate();
  const [token] = useState(
    () => new URLSearchParams(linkHash.replace(/^#/, '')).get('token') || null
  );
  const [confirmState, setConfirmState] = useState<ConfirmState>('idle');
  const preview = usePolledQuery(
    async () => {
      const { data } = await partPriceAlertsApi.previewUnsubscribe(token ?? '');
      return data;
    },
    {
      enabled: token !== null && confirmState === 'idle',
      intervalMs: REFERENCE_INTERVAL_MS,
      refetchOnFocus: false,
    }
  );
  const isInvalid =
    token === null || confirmState === 'refused' || isRefusal(preview.error);

  useEffect(() => {
    const cleanHash = withoutLinkTokens(hash);
    if (cleanHash === hash) return;
    void navigate(
      { pathname, search, hash: cleanHash },
      { replace: true, state: { linkHash: hash } }
    );
  }, [hash, navigate, pathname, search]);

  const handleUnsubscribe = async (linkToken: string) => {
    setConfirmState('submitting');
    try {
      await partPriceAlertsApi.confirmUnsubscribe(linkToken);
      setConfirmState('done');
    } catch (error) {
      setConfirmState(isRefusal(error) ? 'refused' : 'failed');
    }
  };

  if (confirmState !== 'done' && !isInvalid) {
    if (preview.isLoading) {
      return (
        <AuthCard title="Price alert">
          <Spinner className="flex justify-center" />
        </AuthCard>
      );
    }
    const isSubmitting = confirmState === 'submitting';
    return (
      <AuthCard title="Turn off this price alert?">
        <p className="text-center text-sm text-gray-400">
          You will stop getting price drop emails for{' '}
          <span className="font-medium text-white break-words">
            {preview.data?.part_name ?? 'your watched part'}
          </span>
          .
        </p>
        <ErrorAlert message={confirmState === 'failed' ? UNREACHABLE : null} />
        <Button
          type="button"
          className="w-full"
          disabled={isSubmitting}
          onClick={() => void handleUnsubscribe(token)}
        >
          {isSubmitting ? 'Unsubscribing...' : 'Unsubscribe'}
        </Button>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Price alert">
      {confirmState === 'done' ? (
        <ConfirmationAlert message={UNSUBSCRIBED} />
      ) : (
        <ErrorAlert message={INVALID} />
      )}
      <AuthRedirectLink text="Back to" linkText="Home" to="/" />
    </AuthCard>
  );
}

export default UnsubscribeAlert;
