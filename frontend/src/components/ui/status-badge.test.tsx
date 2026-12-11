import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { PriorityBadge, StatusBadge } from './status-badge';

describe('StatusBadge', () => {
  it.each([
    ['pending', 'Pending'],
    ['in_progress', 'In Progress'],
    ['resolved', 'Resolved'],
    ['dismissed', 'Dismissed'],
  ] as const)('labels the %s status "%s"', (variant, label) => {
    render(<StatusBadge variant={variant} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it('shows its children in place of the status label', () => {
    render(<StatusBadge variant="resolved">Fixed upstream</StatusBadge>);
    expect(screen.getByText('Fixed upstream')).toBeInTheDocument();
    expect(screen.queryByText('Resolved')).toBeNull();
  });

  it('gives each status its own tone', () => {
    const { rerender } = render(<StatusBadge variant="pending" />);
    const pendingClass = screen.getByText('Pending').className;
    rerender(<StatusBadge variant="resolved" />);
    expect(screen.getByText('Resolved').className).not.toBe(pendingClass);
  });
});

describe('PriorityBadge', () => {
  it.each([
    ['low', 'Low'],
    ['medium', 'Medium'],
    ['high', 'High'],
    ['critical', 'Critical'],
  ] as const)('labels the %s priority "%s"', (priority, label) => {
    render(<PriorityBadge priority={priority} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it('passes span attributes through to the badge', () => {
    render(<PriorityBadge priority="critical" title="Needs a fix today" />);
    expect(screen.getByText('Critical')).toHaveAttribute(
      'title',
      'Needs a fix today'
    );
  });
});
