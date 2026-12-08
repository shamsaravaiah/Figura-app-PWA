/** What the shopper reads when a try-on fails before a result comes back. */
const MESSAGES = {
  tryon_busy: 'We’re making a lot of outfits right now. Try again in a minute.',
  timeout: 'This one is taking longer than usual. Try again in a minute.',
  offline: 'You’re offline. Your outfit is kept — try again when you’re back online.'
};

export function tryOnErrorMessage(err) {
  return MESSAGES[err?.code] || 'Something went wrong while creating your outfit.';
}
