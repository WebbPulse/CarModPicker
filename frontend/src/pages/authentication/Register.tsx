import type React from 'react';
import { useState } from 'react';
import { FaEnvelope, FaEye, FaEyeSlash, FaLock, FaUser } from 'react-icons/fa';
import { GiRaceCar } from 'react-icons/gi';
import { Link, useNavigate } from 'react-router-dom';
import {
  Alert,
  AlertDescription,
  ConfirmationAlert,
  ErrorAlert,
} from '../../components/ui/alert';
import { Button, Input } from '@webbpulse/ui';
import OAuthProviderButtons from '../../components/authentication/OAuthProviderButtons';
import { register, requestVerificationEmail } from '../../api/identityAuth';

/**
 * The page an OAuth sign-up returns to. The login page reads the callback
 * markers, so a refusal or a second-factor step is shown there.
 */
const OAUTH_RETURN_PATH = '/login';

/**
 * The OAuth sign-up options that lead the page while confirmation emails are
 * delayed. Renders nothing when the identity service offers no provider.
 *
 * @param props - Whether the buttons are disabled.
 * @returns The delay note, the provider buttons and a divider.
 */
function OAuthSignUp({ disabled }: { disabled: boolean }) {
  return (
    <OAuthProviderButtons
      returnTo={OAUTH_RETURN_PATH}
      disabled={disabled}
      before={
        <p role="note" className="pb-2 text-sm text-muted-foreground">
          Confirmation emails are delayed right now. To start right away, use
          one of these options instead of a password.
        </p>
      }
      after={
        <div className="flex items-center gap-3 py-4">
          <div className="h-px flex-1 bg-muted"></div>
          <span className="text-xs text-muted-foreground uppercase tracking-wider">
            or sign up with email
          </span>
          <div className="h-px flex-1 bg-muted"></div>
        </div>
      }
    />
  );
}

/** Props for {@link CheckYourEmail}. */
interface CheckYourEmailProps {
  email: string;
}

/**
 * What a registration that needs the address confirmed lands on. It reads the
 * same whether the address was new or already taken, and offers to send the
 * confirmation link again.
 *
 * @param props - The address the user registered with.
 * @returns The check-your-email panel.
 */
function CheckYourEmail({ email }: CheckYourEmailProps) {
  const [isSending, setIsSending] = useState(false);
  const [resent, setResent] = useState<string | null>(null);
  const [resendError, setResendError] = useState<string | null>(null);

  const handleResend = async () => {
    setIsSending(true);
    setResent(null);
    setResendError(null);
    try {
      const outcome = await requestVerificationEmail(email);
      if (outcome.ok) {
        setResent(outcome.message);
      } else {
        setResendError(outcome.message);
      }
    } finally {
      setIsSending(false);
    }
  };

  return (
    <div className="space-y-6 text-center" role="status">
      <FaEnvelope className="mx-auto text-primary text-3xl" />
      <h3 className="text-xl font-semibold text-white">Check your email</h3>
      <p className="text-muted-foreground">
        You need to confirm{' '}
        <span className="font-semibold text-foreground">{email}</span> before
        you can sign in. Confirmation emails are delayed right now, so the link
        may not arrive yet. Follow it when it does, then sign in.
      </p>
      <ConfirmationAlert message={resent} />
      <ErrorAlert message={resendError} />
      <p className="text-muted-foreground text-sm">
        Didn't get it?{' '}
        <button
          type="button"
          onClick={() => void handleResend()}
          disabled={isSending}
          className="text-primary hover:text-primary/90 font-semibold transition-colors duration-300 disabled:opacity-50"
        >
          {isSending ? 'Sending...' : 'Resend the email'}
        </button>
      </p>
    </div>
  );
}

/**
 * Account registration form.
 *
 * @returns The registration page.
 */
function Register() {
  const [username, setUsername] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const navigate = useNavigate();
  const [apiError, setApiError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [pendingEmail, setPendingEmail] = useState<string | null>(null);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setApiError(null);

    if (password !== confirmPassword) {
      setApiError("Passwords don't match.");
      return;
    }

    if (!username.trim() || !email.trim() || !password.trim()) {
      setApiError('All fields are required.');
      return;
    }

    if (password.length < 8) {
      setApiError('Password must be at least 8 characters long.');
      return;
    }

    setIsLoading(true);
    try {
      const result = await register(username, email, password);
      if (result.status === 'registered') {
        void navigate('/login');
      } else if (result.status === 'verification_required') {
        setPendingEmail(email);
      } else {
        setApiError(result.error);
      }
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center py-12 px-4 sm:px-6 lg:px-8">
      {/* Background Elements */}
      <div className="absolute inset-0 overflow-hidden">
        <div className="absolute -top-40 -right-40 w-80 h-80 bg-primary/10 rounded-full blur-3xl animate-float"></div>
        <div
          className="absolute -bottom-40 -left-40 w-80 h-80 bg-purple-500/10 rounded-full blur-3xl animate-float"
          style={{ animationDelay: '1s' }}
        ></div>
      </div>

      <div className="relative z-10 w-full max-w-md">
        <div className="border border-white/10 bg-white/5 backdrop-blur-xl supports-[backdrop-filter]:bg-white/5 rounded-2xl p-8 animate-slideInUp">
          {/* Header */}
          <div className="text-center mb-8">
            <div className="flex justify-center mb-4">
              <div className="w-16 h-16 bg-primary rounded-2xl flex items-center justify-center shadow-lg">
                <GiRaceCar className="text-primary-foreground text-2xl" />
              </div>
            </div>
            <h2 className="text-3xl font-bold text-white mb-2">
              Join CarModPicker
            </h2>
            <p className="text-muted-foreground">
              Create your account and start building
            </p>
          </div>

          {/* Form */}
          {pendingEmail === null && <OAuthSignUp disabled={isLoading} />}
          {pendingEmail !== null ? (
            <CheckYourEmail email={pendingEmail} />
          ) : (
            <form onSubmit={(e) => void handleSubmit(e)} className="space-y-6">
              <div>
                <label
                  htmlFor="username"
                  className="block text-sm font-medium text-foreground mb-2"
                >
                  Username
                </label>
                <div className="relative">
                  <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">
                    <FaUser />
                  </span>
                  <Input
                    id="username"
                    name="username"
                    type="text"
                    autoComplete="username"
                    required
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    placeholder="Choose a username"
                    disabled={isLoading}
                    className="pl-10"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="email"
                  className="block text-sm font-medium text-foreground mb-2"
                >
                  Email address
                </label>
                <div className="relative">
                  <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">
                    <FaEnvelope />
                  </span>
                  <Input
                    id="email"
                    name="email"
                    type="email"
                    autoComplete="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    disabled={isLoading}
                    className="pl-10"
                  />
                </div>
              </div>

              <div>
                <label
                  htmlFor="password"
                  className="block text-sm font-medium text-foreground mb-2"
                >
                  Password
                </label>
                <div className="relative">
                  <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">
                    <FaLock />
                  </span>
                  <Input
                    id="password"
                    name="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Create a password"
                    disabled={isLoading}
                    className="pl-10 pr-10"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-white transition-colors"
                  >
                    {showPassword ? <FaEyeSlash /> : <FaEye />}
                  </button>
                </div>
                <div className="mt-2 text-sm text-muted-foreground">
                  Must be at least 8 characters
                </div>
              </div>

              <div>
                <label
                  htmlFor="confirm-password"
                  className="block text-sm font-medium text-foreground mb-2"
                >
                  Confirm Password
                </label>
                <div className="relative">
                  <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">
                    <FaLock />
                  </span>
                  <Input
                    id="confirm-password"
                    name="confirm-password"
                    type={showConfirmPassword ? 'text' : 'password'}
                    autoComplete="new-password"
                    required
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Confirm your password"
                    disabled={isLoading}
                    aria-invalid={
                      password !== confirmPassword && !!confirmPassword
                    }
                    className="pl-10 pr-10"
                  />
                  <button
                    type="button"
                    onClick={() => setShowConfirmPassword(!showConfirmPassword)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-white transition-colors"
                  >
                    {showConfirmPassword ? <FaEyeSlash /> : <FaEye />}
                  </button>
                </div>
                {password !== confirmPassword && confirmPassword && (
                  <div className="mt-2 text-sm text-destructive">
                    Passwords don't match
                  </div>
                )}
              </div>

              {apiError && (
                <div className="animate-slideInUp">
                  <Alert variant="destructive">
                    <AlertDescription>{apiError}</AlertDescription>
                  </Alert>
                </div>
              )}

              <Button
                type="submit"
                loading={isLoading}
                disabled={isLoading}
                className="w-full"
                size="lg"
              >
                {isLoading ? 'Creating account...' : 'Create account'}
              </Button>
            </form>
          )}

          {/* Footer */}
          <div className="mt-8 text-center">
            <p className="text-muted-foreground text-sm">
              Already have an account?{' '}
              <Link
                to="/login"
                className="text-primary hover:text-primary/90 font-semibold transition-colors duration-300"
              >
                Sign in
              </Link>
            </p>
          </div>
        </div>

        {/* Additional Info */}
        <div className="mt-8 text-center">
          <p className="text-muted-foreground text-xs">
            By creating an account, you agree to our{' '}
            <Link
              to="/terms-of-service"
              className="text-muted-foreground hover:text-white transition-colors"
            >
              Terms of Service
            </Link>{' '}
            and{' '}
            <Link
              to="/privacy-policy"
              className="text-muted-foreground hover:text-white transition-colors"
            >
              Privacy Policy
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}

export default Register;
