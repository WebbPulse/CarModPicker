/**
 * Shared class name helper for Tailwind.
 */

import { createCn } from '@webbpulse/ui';
import { twMerge } from 'tailwind-merge';

/**
 * Joins class names and resolves conflicting Tailwind utilities, so a caller's
 * className overrides a component's defaults.
 */
export const cn = createCn(twMerge);
