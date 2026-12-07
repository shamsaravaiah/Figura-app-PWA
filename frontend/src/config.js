const env = import.meta.env;

export const config = {
  useMocks: String(env.VITE_USE_MOCKS ?? 'true') !== 'false',
  apiBase: (env.VITE_API_BASE || '/api').replace(/\/$/, ''),
  authMode: env.VITE_AUTH_MODE || 'swa',
  /** Google Identity Services client ID (same value as backend GOOGLE_OAUTH_CLIENT_ID). */
  googleClientId: env.VITE_GOOGLE_CLIENT_ID || '',
  /** Guest gets exactly one free try-on with one garment. */
  guestFreeTryOns: 1,
  requestTimeoutMs: 15000,
  tryOnPollMs: 1500,
  tryOnTimeoutMs: 120000,
  introMs: 3000,
  supportEmail: 'hello@myfigura.com'
};
