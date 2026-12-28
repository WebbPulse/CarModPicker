import type { ReactElement } from 'react';
import { describe, expect, it } from 'vitest';
import Footer from '../components/layout/globalFooter/Footer';
import { render, screen, testScenarios } from '../test/utils/test-utils';
import ContactUs from './ContactUs';
import Pricing from './Pricing';
import PrivacyPolicy from './PrivacyPolicy';
import TermsOfService from './TermsOfService';

interface Surface {
  name: string;
  element: ReactElement;
}

const SURFACES: Surface[] = [
  { name: 'footer', element: <Footer /> },
  { name: 'contact page', element: <ContactUs /> },
  { name: 'pricing page', element: <Pricing /> },
  { name: 'privacy policy', element: <PrivacyPolicy /> },
  { name: 'terms of service', element: <TermsOfService /> },
];

const PERSONAL_CALLOUTS =
  /tyler|linkedin\.com\/in\/|by an individual|one person|founder/i;
const INCORPORATION_CLAIMS = /\bLLC\b|\bInc\b|\bregistered (company|in)\b/i;

describe('consumer-facing content names WebbPulse, not a person', () => {
  it.each(SURFACES)(
    'renders the $name without a personal name, address or profile link',
    ({ element }) => {
      const { container } = render(element, testScenarios.unauthenticated);
      expect(container).not.toBeEmptyDOMElement();
      expect(container.innerHTML).not.toMatch(PERSONAL_CALLOUTS);
      expect(container.innerHTML).not.toMatch(INCORPORATION_CLAIMS);
    }
  );

  it.each([
    { name: 'privacy policy', element: <PrivacyPolicy /> },
    { name: 'terms of service', element: <TermsOfService /> },
  ])('names WebbPulse as the operator in the $name', ({ element }) => {
    const { container } = render(element, testScenarios.unauthenticated);
    expect(container).toHaveTextContent(/operated by WebbPulse/);
  });

  it('sends every contact page address to the WebbPulse support inbox', () => {
    render(<ContactUs />, testScenarios.unauthenticated);
    const links = screen.getAllByRole('link', {
      name: 'support@webbpulse.com',
    });
    expect(links).toHaveLength(3);
    for (const link of links) {
      expect(link).toHaveAttribute('href', 'mailto:support@webbpulse.com');
    }
  });

  it('links the footer GitHub icon to the WebbPulse organization', () => {
    const { container } = render(<Footer />, testScenarios.unauthenticated);
    expect(
      container.querySelector('a[href="https://github.com/WebbPulse"]')
    ).toBeInTheDocument();
  });
});
