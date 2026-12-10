import { describe, expect, it } from 'vitest';
import { render, screen, testScenarios } from '../test/utils/test-utils';
import TermsOfService from './TermsOfService';

describe('TermsOfService page', () => {
  it('renders the page heading and the machine-readable last-updated date', () => {
    render(<TermsOfService />, testScenarios.unauthenticated);
    expect(
      screen.getByRole('heading', { level: 1, name: 'Terms of Service' })
    ).toBeInTheDocument();
    expect(
      screen.getByText(/last updated:/i, { selector: 'p' })
    ).toHaveTextContent('Last updated: April 15, 2026');
    expect(screen.getByText('April 15, 2026')).toHaveAttribute(
      'dateTime',
      '2026-04-15'
    );
  });

  it('renders each numbered section as a region a link can anchor to', () => {
    render(<TermsOfService />, testScenarios.unauthenticated);
    expect(
      screen.getByRole('region', { name: '1. The Service' })
    ).toHaveAttribute('id', '1-the-service');
    expect(screen.getByRole('region', { name: '11. DMCA' })).toHaveAttribute(
      'id',
      '11-dmca'
    );
    expect(screen.getAllByRole('heading', { level: 2 })).toHaveLength(16);
  });

  it('links every contact address to a mailto and the privacy policy to its page', () => {
    render(<TermsOfService />, testScenarios.unauthenticated);
    const contactLinks = screen.getAllByRole('link', {
      name: 'tyler@webbpulse.com',
    });
    expect(contactLinks).toHaveLength(4);
    for (const link of contactLinks) {
      expect(link).toHaveAttribute('href', 'mailto:tyler@webbpulse.com');
    }
    expect(
      screen.getByRole('link', { name: 'Privacy Policy' })
    ).toHaveAttribute('href', '/privacy-policy');
  });
});
