import type React from 'react';

/**
 * A vertical rule between header navigation groups.
 *
 * @returns The separator.
 */
const HeaderSeparator: React.FC = () => {
  return <li className="w-px bg-gray-500 self-stretch"></li>;
};

export default HeaderSeparator;
