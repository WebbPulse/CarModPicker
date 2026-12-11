import { useSearchParams } from 'react-router-dom';
import AuthCard from '../../components/auth/AuthCard';
import { ErrorAlert, ConfirmationAlert } from '../../components/ui/alert';
import AuthRedirectLink from '../../components/auth/AuthRedirectLink';

/**
 * Shows the outcome of an email verification attempt.
 *
 * @returns The verification outcome page.
 */
function VerifyEmailConfirm() {
  const [searchParams] = useSearchParams();
  const status = searchParams.get('status') || null;
  const message = searchParams.get('message') || null;

  return (
    <AuthCard title="Email Verification Result">
      <div>
        {status === 'success' && <ConfirmationAlert message={message} />}
        {status === 'info' && <ConfirmationAlert message={message} />}
        {status === 'error' && <ErrorAlert message={message} />}
        {!status && (
          <>
            <ErrorAlert message="Invalid or missing verification link. Please request a new verification email if needed." />
            <AuthRedirectLink
              text="Request a new"
              linkText="Verification Email"
              to="/verify-email"
            />
          </>
        )}
        {status && <AuthRedirectLink text="Back to" linkText="Home" to="/" />}
      </div>
    </AuthCard>
  );
}
export default VerifyEmailConfirm;
