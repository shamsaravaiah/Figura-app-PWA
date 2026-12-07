import { config } from '../config.js';
import { recommendSize } from '../api/mock/fit.js';

/** Synchronous "your size" for list/cards. Production products carry a server-computed `yourSize`. */
export function recommendSizeSafe(product, measurements) {
  if (!product) return null;
  if (product.yourSize) return product.yourSize;
  if (!config.useMocks || !measurements) return null;
  return recommendSize(product, measurements).recommended || null;
}
