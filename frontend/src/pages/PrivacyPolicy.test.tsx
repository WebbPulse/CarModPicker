import { describe, expect, it } from 'vitest';
import { render, screen, testScenarios } from '../test/utils/test-utils';
import PrivacyPolicy from './PrivacyPolicy';

describe('PrivacyPolicy page', () => {
  it('renders the page heading and the machine-readable last-updated date', () => {
    render(<PrivacyPolicy />, testScenarios.unauthenticated);
    expect(
      screen.getByRole('heading', { level: 1, name: 'Privacy Policy' })
    ).toBeInTheDocument();
    expect(
      screen.getByText(/last updated:/i, { selector: 'p' })
    ).toHaveTextContent('Last updated: April 18, 2026');
    expect(screen.getByText('April 18, 2026')).toHaveAttribute(
      'dateTime',
      '2026-04-18'
    );
  });

  it('renders each numbered section as a region a link can anchor to', () => {
    render(<PrivacyPolicy />, testScenarios.unauthenticated);
    expect(
      screen.getByRole('region', { name: '1. Information We Collect' })
    ).toHaveAttribute('id', '1-information-we-collect');
    expect(screen.getByRole('region', { name: '12. Contact' })).toHaveAttribute(
      'id',
      '12-contact'
    );
    expect(screen.getAllByRole('heading', { level: 2 })).toHaveLength(12);
  });

  it('links every contact address to a mailto and the terms to their page', () => {
    render(<PrivacyPolicy />, testScenarios.unauthenticated);
    const contactLinks = screen.getAllByRole('link', {
      name: 'tyler@webbpulse.com',
    });
    expect(contactLinks).toHaveLength(3);
    for (const link of contactLinks) {
      expect(link).toHaveAttribute('href', 'mailto:tyler@webbpulse.com');
    }
    expect(
      screen.getByRole('link', { name: 'Terms of Service' })
    ).toHaveAttribute('href', '/terms-of-service');
  });
});
