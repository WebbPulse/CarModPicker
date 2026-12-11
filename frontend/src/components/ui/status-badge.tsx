import type * as React from 'react';
import { Badge, type BadgeProps, type BadgeVariant } from '@webbpulse/ui';

/** A moderation status a report or bug report can be in. */
export type ReviewStatus = 'pending' | 'in_progress' | 'resolved' | 'dismissed';

/** A bug report's triage priority. */
export type ReviewPriority = 'low' | 'medium' | 'high' | 'critical';

const statusTones: Record<ReviewStatus, BadgeVariant> = {
  pending: 'warning',
  in_progress: 'info',
  resolved: 'success',
  dismissed: 'neutral',
};

const statusLabels: Record<ReviewStatus, string> = {
  pending: 'Pending',
  in_progress: 'In Progress',
  resolved: 'Resolved',
  dismissed: 'Dismissed',
};

const priorityTones: Record<ReviewPriority, BadgeVariant> = {
  low: 'neutral',
  medium: 'info',
  high: 'warning',
  critical: 'destructive',
};

const priorityLabels: Record<ReviewPriority, string> = {
  low: 'Low',
  medium: 'Medium',
  high: 'High',
  critical: 'Critical',
};

/** Props for StatusBadge: Badge props with a review status in place of the tone. */
export interface StatusBadgeProps extends Omit<BadgeProps, 'variant'> {
  variant: ReviewStatus;
  children?: React.ReactNode;
}

/**
 * A Badge toned and labelled for a moderation status.
 *
 * @param props - The status, plus optional children that replace its label.
 * @returns The badge element.
 */
export function StatusBadge({
  variant,
  children,
  ...props
}: StatusBadgeProps): React.JSX.Element {
  return (
    <Badge variant={statusTones[variant]} {...props}>
      {children ?? statusLabels[variant]}
    </Badge>
  );
}

/** Props for PriorityBadge: Badge props with a priority in place of the tone. */
export interface PriorityBadgeProps extends Omit<BadgeProps, 'variant'> {
  priority: ReviewPriority;
  children?: React.ReactNode;
}

/**
 * A Badge toned and labelled for a bug report priority.
 *
 * @param props - The priority, plus optional children that replace its label.
 * @returns The badge element.
 */
export function PriorityBadge({
  priority,
  children,
  ...props
}: PriorityBadgeProps): React.JSX.Element {
  return (
    <Badge variant={priorityTones[priority]} {...props}>
      {children ?? priorityLabels[priority]}
    </Badge>
  );
}
