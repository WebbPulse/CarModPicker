/**
 * A key segment for infinite lists that must read page one on every mount.
 */

import { useState } from 'react';

const mounts = { count: 0 };

/**
 * Returns a value unique to this mount. `useInfiniteList` draws a list it has
 * cached without its total, so a list that shows a total keys its reads by
 * mount and always takes the total from a fresh page one.
 *
 * @returns The key segment, stable until the component unmounts.
 */
export function useMountKey(): string {
  const [key] = useState(() => {
    mounts.count += 1;
    return `mount-${mounts.count}`;
  });
  return key;
}
