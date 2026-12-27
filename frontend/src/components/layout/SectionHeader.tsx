import type React from 'react';

interface SectionHeaderProps {
  title: React.ReactNode;
  className?: string;
}

/**
 * A section's heading within a page.
 *
 * @returns The section heading.
 */
const SectionHeader: React.FC<SectionHeaderProps> = ({
  title,
  className = '',
}) => {
  return (
    <div className={`mb-4 ${className}`}>
      <h2 className="text-xl font-semibold text-white">{title}</h2>
    </div>
  );
};

export default SectionHeader;
