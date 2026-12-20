export type AuthConfig = { region: string; pool_id: string; client_id: string; domain: string; guest: string };
let configPromise: Promise<AuthConfig> | undefined;
let refreshPromise: Promise<string> | undefined;

export function loadAuthConfig(): Promise<AuthConfig> {
  return configPromise ??= fetch('/api/org/config', { cache: 'no-store' }).then(async response => {
    if (!response.ok) throw new Error('Sign-in is temporarily unavailable.');
    return await response.json() as AuthConfig;
  }).catch(error => { configPromise = undefined; throw error; });
}

type Tokens = { AccessToken: string; RefreshToken?: string };
type AuthResult = { AuthenticationResult?: Tokens; ChallengeName?: string };
export class CognitoError extends Error {
  constructor(public code: string, message: string) { super(message); }
}
export async function cognito<T = unknown>(operation: string, fields: Record<string, unknown>): Promise<T> {
  const config = await loadAuthConfig();
  const response = await fetch(`https://cognito-idp.${config.region}.amazonaws.com/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-amz-json-1.1', 'X-Amz-Target': `AWSCognitoIdentityProviderService.${operation}` },
    body: JSON.stringify({ ClientId: config.client_id, ...fields }),
  });
  const data = await response.json();
  if (!response.ok) throw new CognitoError(String(data.__type || '').split('#').pop() || '', data.message || 'Authentication failed. Try again.');
  return data as T;
}
function store(tokens: Tokens) {
  sessionStorage.setItem('snowglobe-access-token', tokens.AccessToken);
  if (tokens.RefreshToken) sessionStorage.setItem('snowglobe-refresh-token', tokens.RefreshToken);
}
export async function signIn(email: string, password: string) {
  const result = await cognito<AuthResult>('InitiateAuth', { AuthFlow: 'USER_PASSWORD_AUTH', AuthParameters: { USERNAME: email, PASSWORD: password } });
  if (!result.AuthenticationResult) throw new Error('This account requires an additional sign-in step. Please contact the organizer support.');
  sessionStorage.setItem('snowglobe-auth-method', 'direct');
  store(result.AuthenticationResult);
}
export async function accessToken(): Promise<string> {
  const token = sessionStorage.getItem('snowglobe-access-token');
  if (!token) throw new Error('Your session has expired. Sign in again.');
  try {
    const payload = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    if (Number(JSON.parse(atob(payload)).exp) > Date.now() / 1000 + 300) return token;
  } catch { /* Attempt a refresh. */ }
  return refreshPromise ??= (async () => {
    const refresh = sessionStorage.getItem('snowglobe-refresh-token');
    if (!refresh) throw new Error('Your session has expired. Sign in again.');
    if (sessionStorage.getItem('snowglobe-auth-method') === 'direct') {
      const result = await cognito<AuthResult>('InitiateAuth', { AuthFlow: 'REFRESH_TOKEN_AUTH', AuthParameters: { REFRESH_TOKEN: refresh } });
      if (!result.AuthenticationResult) throw new Error('Session refresh failed.');
      store(result.AuthenticationResult);
      return result.AuthenticationResult.AccessToken;
    }
    const config = await loadAuthConfig();
    const body = new URLSearchParams({ grant_type: 'refresh_token', client_id: config.client_id, refresh_token: refresh });
    const response = await fetch(config.domain + '/oauth2/token', { method: 'POST', body });
    const result = await response.json();
    if (!response.ok || !result.access_token) throw new Error('Session refresh failed.');
    store({ AccessToken: result.access_token });
    return result.access_token as string;
  })().catch(error => { clearSession(); throw error; }).finally(() => { refreshPromise = undefined; });
}
export async function authorizationHeaders(): Promise<Record<string, string>> {
  return { Authorization: 'Bearer ' + await accessToken() };
}
export function clearSession() {
  for (const key of ['snowglobe-access-token', 'snowglobe-refresh-token', 'snowglobe-auth-method']) sessionStorage.removeItem(key);
}
export async function logout() {
  const refresh = sessionStorage.getItem('snowglobe-refresh-token');
  try { if (refresh) await cognito('RevokeToken', { Token: refresh }); }
  finally { clearSession(); location.assign('/'); }
}
