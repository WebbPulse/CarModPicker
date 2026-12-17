import { describe, it, expect, beforeEach, vi } from 'vitest';
import {
  render,
  screen,
  fireEvent,
  waitFor,
} from '../../test/utils/test-utils';

const enrolTotp = vi.fn();
const activateTotp = vi.fn();
const disableTotp = vi.fn();
const regenerateRecoveryCodes = vi.fn();
let clientIsNull = false;

vi.mock('../../api/identityClient', () => ({
  getIdentityClient: () =>
    clientIsNull
      ? null
      : { enrolTotp, activateTotp, disableTotp, regenerateRecoveryCodes },
  identityOriginFrom: (v: string) => v,
  resetIdentityClientForTests: () => undefined,
}));

import IdentityTotpSettings from './IdentityTotpSettings';

/** An enrolment the server accepted, with a scannable URI. */
const anEnrolment = {
  ok: true,
  secret: 'JBSWY3DPEHPK3PXP',
  provisioningUri:
    'otpauth://totp/CarModPicker:someone@example.test?secret=JBSWY3DPEHPK3PXP&issuer=CarModPicker',
};

const TEN_CODES = Array.from({ length: 10 }, (_, i) => `code-${String(i)}`);

/** Types into whichever code field the current step is showing. */
const typeCode = (value: string) => {
  fireEvent.change(screen.getByPlaceholderText('Code'), {
    target: { value },
  });
};

beforeEach(() => {
  vi.clearAllMocks();
  clientIsNull = false;
});

describe('IdentityTotpSettings when no factor is enrolled', () => {
  it('offers setup and shows the secret and a QR code', async () => {
    enrolTotp.mockResolvedValue(anEnrolment);
    render(<IdentityTotpSettings enabled={false} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /set up two-factor/i }));
    expect(await screen.findByText('JBSWY3DPEHPK3PXP')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /qr code/i })).toBeInTheDocument();
  });

  it('activates with the code and shows the recovery codes once', async () => {
    enrolTotp.mockResolvedValue(anEnrolment);
    activateTotp.mockResolvedValue({ ok: true, recoveryCodes: TEN_CODES });
    const onChanged = vi.fn();
    render(<IdentityTotpSettings enabled={false} onChanged={onChanged} />);
    fireEvent.click(screen.getByRole('button', { name: /set up two-factor/i }));
    await screen.findByText('JBSWY3DPEHPK3PXP');
    typeCode('123456');
    fireEvent.click(screen.getByRole('button', { name: /turn on/i }));

    expect(await screen.findByText('code-0')).toBeInTheDocument();
    expect(screen.getByText('code-9')).toBeInTheDocument();
    expect(activateTotp).toHaveBeenCalledWith({ code: '123456' });
    expect(onChanged).toHaveBeenCalled();
  });

  it('will not let the codes be dismissed until they are confirmed saved', async () => {
    enrolTotp.mockResolvedValue(anEnrolment);
    activateTotp.mockResolvedValue({ ok: true, recoveryCodes: TEN_CODES });
    render(<IdentityTotpSettings enabled={false} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /set up two-factor/i }));
    await screen.findByText('JBSWY3DPEHPK3PXP');
    typeCode('123456');
    fireEvent.click(screen.getByRole('button', { name: /turn on/i }));
    await screen.findByText('code-0');

    const done = screen.getByRole('button', { name: /done/i });
    expect(done).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox'));
    expect(done).not.toBeDisabled();
  });

  it('renders the refusal sentence for a mistyped activation code', async () => {
    enrolTotp.mockResolvedValue(anEnrolment);
    activateTotp.mockResolvedValue({
      ok: false,
      reason: 'invalid-code',
      message: 'That code is not right. Check your authenticator app.',
    });
    render(<IdentityTotpSettings enabled={false} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /set up two-factor/i }));
    await screen.findByText('JBSWY3DPEHPK3PXP');
    typeCode('000000');
    fireEvent.click(screen.getByRole('button', { name: /turn on/i }));
    expect(
      await screen.findByText(/check your authenticator app/i)
    ).toBeInTheDocument();
  });

  it('renders the refusal sentence for an expired enrolment', async () => {
    enrolTotp.mockResolvedValue(anEnrolment);
    activateTotp.mockResolvedValue({
      ok: false,
      reason: 'no-pending-enrolment',
      message: 'That enrolment expired. Start again to get a fresh QR code.',
    });
    render(<IdentityTotpSettings enabled={false} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /set up two-factor/i }));
    await screen.findByText('JBSWY3DPEHPK3PXP');
    typeCode('123456');
    fireEvent.click(screen.getByRole('button', { name: /turn on/i }));
    expect(
      await screen.findByText(/start again to get a fresh qr code/i)
    ).toBeInTheDocument();
  });

  it('renders a failed enrolment request instead of the session sentence', async () => {
    enrolTotp.mockResolvedValue({
      ok: false,
      reason: 'request-failed',
      code: undefined,
      message: 'That request could not be completed. Try again.',
      error: new Error('offline'),
    });
    render(<IdentityTotpSettings enabled={false} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /set up two-factor/i }));
    expect(
      await screen.findByText(/could not be completed/i)
    ).toBeInTheDocument();
    expect(screen.queryByText(/session has ended/i)).not.toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /set up two-factor/i })
    ).toBeInTheDocument();
  });

  it('asks for a fresh sign in when enrolment throws', async () => {
    enrolTotp.mockRejectedValue(new Error('unauthorized'));
    render(<IdentityTotpSettings enabled={false} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /set up two-factor/i }));
    expect(await screen.findByText(/session has ended/i)).toBeInTheDocument();
  });

  it('abandons an enrolment on cancel without activating it', async () => {
    enrolTotp.mockResolvedValue(anEnrolment);
    render(<IdentityTotpSettings enabled={false} onChanged={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /set up two-factor/i }));
    await screen.findByText('JBSWY3DPEHPK3PXP');
    fireEvent.click(screen.getByRole('button', { name: /cancel/i }));
    await waitFor(() => {
      expect(
        screen.getByRole('button', { name: /set up two-factor/i })
      ).toBeInTheDocument();
    });
    expect(activateTotp).not.toHaveBeenCalled();
  });
});

describe('IdentityTotpSettings when a factor is enrolled', () => {
  it('disables with only a code, no account password', async () => {
    disableTotp.mockResolvedValue({ ok: true });
    const onChanged = vi.fn();
    render(<IdentityTotpSettings enabled={true} onChanged={onChanged} />);
    typeCode('123456');
    fireEvent.click(screen.getByRole('button', { name: /turn off/i }));
    expect(
      await screen.findByText(/two factor authentication is off/i)
    ).toBeInTheDocument();
    expect(disableTotp).toHaveBeenCalledWith({ code: '123456' });
    expect(onChanged).toHaveBeenCalled();
    expect(screen.queryByLabelText(/password/i)).not.toBeInTheDocument();
  });

  it('replaces the recovery codes and shows the new set', async () => {
    regenerateRecoveryCodes.mockResolvedValue({
      ok: true,
      recoveryCodes: TEN_CODES,
    });
    render(<IdentityTotpSettings enabled={true} onChanged={vi.fn()} />);
    typeCode('123456');
    fireEvent.click(
      screen.getByRole('button', { name: /replace recovery codes/i })
    );
    expect(await screen.findByText('code-0')).toBeInTheDocument();
    expect(regenerateRecoveryCodes).toHaveBeenCalledWith({ code: '123456' });
  });

  it('keeps both actions inert until a code is entered', () => {
    render(<IdentityTotpSettings enabled={true} onChanged={vi.fn()} />);
    expect(screen.getByRole('button', { name: /turn off/i })).toBeDisabled();
    expect(
      screen.getByRole('button', { name: /replace recovery codes/i })
    ).toBeDisabled();
  });

  it('trims a pasted code before sending it', async () => {
    disableTotp.mockResolvedValue({ ok: true });
    render(<IdentityTotpSettings enabled={true} onChanged={vi.fn()} />);
    typeCode('  123456  ');
    fireEvent.click(screen.getByRole('button', { name: /turn off/i }));
    await waitFor(() => {
      expect(disableTotp).toHaveBeenCalledWith({ code: '123456' });
    });
  });

  it('accepts a recovery code in the same field as a TOTP code', async () => {
    disableTotp.mockResolvedValue({ ok: true });
    render(<IdentityTotpSettings enabled={true} onChanged={vi.fn()} />);
    typeCode('abcd-efgh-ijkl');
    fireEvent.click(screen.getByRole('button', { name: /turn off/i }));
    await waitFor(() => {
      expect(disableTotp).toHaveBeenCalledWith({ code: 'abcd-efgh-ijkl' });
    });
  });

  it('renders the refusal sentence for a rate limited attempt', async () => {
    disableTotp.mockResolvedValue({
      ok: false,
      reason: 'rate-limited',
      message: 'Too many attempts. Wait a few minutes, then try again.',
    });
    render(<IdentityTotpSettings enabled={true} onChanged={vi.fn()} />);
    typeCode('123456');
    fireEvent.click(screen.getByRole('button', { name: /turn off/i }));
    expect(await screen.findByText(/too many attempts/i)).toBeInTheDocument();
  });

  it('keeps the factor on when the disable request fails', async () => {
    const onChanged = vi.fn();
    disableTotp.mockResolvedValue({
      ok: false,
      reason: 'request-failed',
      code: undefined,
      message: 'That request could not be completed. Try again.',
      error: new Error('timeout'),
    });
    render(<IdentityTotpSettings enabled={true} onChanged={onChanged} />);
    typeCode('123456');
    fireEvent.click(screen.getByRole('button', { name: /turn off/i }));
    expect(
      await screen.findByText(/could not be completed/i)
    ).toBeInTheDocument();
    expect(onChanged).not.toHaveBeenCalled();
    expect(screen.queryByText(/session has ended/i)).not.toBeInTheDocument();
  });

  it('renders a refusal naming a policy the server enforces', async () => {
    disableTotp.mockResolvedValue({
      ok: false,
      reason: 'invalid-code',
      message: 'This account requires two factor authentication.',
    });
    render(<IdentityTotpSettings enabled={true} onChanged={vi.fn()} />);
    typeCode('123456');
    fireEvent.click(screen.getByRole('button', { name: /turn off/i }));
    expect(
      await screen.findByText(/account requires two factor/i)
    ).toBeInTheDocument();
  });
});

describe('IdentityTotpSettings in bearer mode', () => {
  it('says it is unavailable rather than throwing on a null client', () => {
    clientIsNull = true;
    render(<IdentityTotpSettings enabled={false} onChanged={vi.fn()} />);
    expect(
      screen.getByText(/not available in this deployment/i)
    ).toBeInTheDocument();
  });
});
