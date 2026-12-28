/**
 * Landing page for a mailed verification link in identity mode.
 *
 * Mounted by `VerifyEmail` only for the `?token=` branch of `/verify-email`.
 * `useEmailVerificationLink` spends the token once and reports the outcome;
 * this file is the markup. An expired, used or incomplete link offers a form
 * that mails a new one, because its reader may have no way to sign in without it.
 */
import { useState, type FormEvent } from 'react';
import {
  LINK_TOKEN_PARAM,
  VERIFY_EMAIL_PATH,
  type AuthClient,
} from '@webbpulse/auth';
import { useEmailVerificationLink } from '@webbpulse/auth/react';
import AuthCard from '../../components/auth/AuthCard';
import AuthForm from '../../components/auth/AuthForm';
import AuthRedirectLink from '../../components/auth/AuthRedirectLink';
import { ConfirmationAlert, ErrorAlert } from '../../components/ui/alert';
import { Button, Input, Spinner } from '@webbpulse/ui';
import { requestVerificationEmail } from '../../api/identityAuth';
import { getIdentityClient } from '../../api/identityClient';
import { useAuth } from '../../hooks/useAuth';
import { openedLinkUrl } from '../../lib/linkQuery';

/** The sentence shown when the link could not be spent at all. */
const FAILED =
  'Could not reach the server to verify your email. Check your connection and try the link again.';

/** The sentence shown when the link arrived without its token. */
const MISSING = 'This link is missing its token. Request a new one.';

/** The sentence shown when the link has expired, was already used or is unknown. */
const SPENT = 'This link has expired or was already used.';

/**
 * The answer to every accepted request, so it never says whether the address
 * has an account.
 */
const REQUESTED =
  'If that address has an account waiting to be confirmed, a new link is on its way.';

/** The sentence shown when the request for a new link never got an answer. */
const UNREACHABLE =
  'Could not reach the server. Check your connection and try again.';

/**
 * Mails a new verification link to an address, without needing a session.
 *
 * @returns The request form, or the confirmation once it was accepted.
 */
const NewLinkForm: React.FC = () => {
  const [email, setEmail] = useState('');
  const [isSubmitted, setIsSubmitted] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const address = email.trim();
    if (!address) {
      setError('Email address cannot be empty.');
      return;
    }
    setError(null);
    setIsLoading(true);
    try {
      const outcome = await requestVerificationEmail(address);
      if (outcome.ok) setIsSubmitted(true);
      else setError(outcome.message);
    } catch {
      setError(UNREACHABLE);
    } finally {
      setIsLoading(false);
    }
  };

  if (isSubmitted) return <ConfirmationAlert message={REQUESTED} />;

  return (
    <AuthForm onSubmit={(event) => void handleSubmit(event)}>
      <div>
        <label
          htmlFor="email"
          className="block text-sm font-medium text-foreground mb-2"
        >
          Email
        </label>
        <Input
          id="email"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          placeholder="you@example.com"
          type="email"
          name="email"
          autoComplete="email"
          disabled={isLoading}
        />
      </div>
      <ErrorAlert message={error} />
      <Button type="submit" className="w-full" disabled={isLoading}>
        {isLoading ? 'Sending...' : 'Send a new link'}
      </Button>
    </AuthForm>
  );
};

/**
 * Spends a mailed verification token once on mount and reports the outcome.
 *
 * @returns The verification status card.
 */
const VerifyEmailTokenBody: React.FC<{ client: AuthClient<unknown> }> = ({
  client,
}) => {
  const { reloadUser } = useAuth();
  const state = useEmailVerificationLink({
    client,
    expectedPath: VERIFY_EMAIL_PATH,
    url: openedLinkUrl(),
    onConfirmed: async () => {
      await reloadUser();
    },
  });

  if (state.kind === 'confirming') {
    return (
      <AuthCard title="Verifying your email">
        <Spinner className="flex justify-center" />
      </AuthCard>
    );
  }

  if (state.kind === 'confirmed') {
    return (
      <AuthCard title="Email verified">
        <ConfirmationAlert message="Your email address is verified. You can use every part of your account now." />
        <AuthRedirectLink text="Go to" linkText="Profile" to="/profile" />
      </AuthCard>
    );
  }

  const message =
    state.kind === 'missing-token'
      ? MISSING
      : state.kind === 'failed'
        ? FAILED
        : state.reason === 'invalid-link'
          ? SPENT
          : state.message;

  return (
    <AuthCard title="Verification failed">
      <ErrorAlert message={message} />
      {state.kind !== 'failed' && <NewLinkForm />}
      <AuthRedirectLink text="Proceed to" linkText="Sign In" to="/login" />
    </AuthCard>
  );
};

/**
 * The verification landing page, or the unavailable notice in bearer mode.
 *
 * @returns The verification landing page or the unavailable notice.
 */
function VerifyEmailToken() {
  const client = getIdentityClient();
  if (client === null) {
    return (
      <AuthCard title="Verify your email">
        <ErrorAlert message="Email verification is not available in this deployment." />
        <AuthRedirectLink text="Proceed to" linkText="Sign In" to="/login" />
      </AuthCard>
    );
  }
  return <VerifyEmailTokenBody client={client} />;
}

export { LINK_TOKEN_PARAM };
export default VerifyEmailToken;
