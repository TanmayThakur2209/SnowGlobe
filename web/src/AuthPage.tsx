import { useState, type FormEvent } from 'react';
import { CognitoError, cognito, signIn } from './auth';
type Mode = 'signin' | 'signup' | 'verify' | 'forgot' | 'reset';
const titles = { signin: 'Welcome back.', signup: 'Make memories yours.', verify: 'Verify your email.', forgot: 'Reset your password.', reset: 'Choose a new password.' };
export default function AuthPage({ initial = 'signin' }: { initial?: Mode }) {
  const [mode, setMode] = useState<Mode>(initial);
  const [identity, setIdentity] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const change = (next: Mode) => { setMode(next); setPassword(''); setCode(''); setError(''); setNotice(''); };
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError(''); setNotice('');
    const username = identity.trim();
    try {
      if (mode === 'signin') { await signIn(username, password); const next = sessionStorage.getItem('snowglobe-return') || '/?library'; sessionStorage.removeItem('snowglobe-return'); location.assign(next); }
      if (mode === 'signup') { await cognito('SignUp', { Username: username, Password: password, UserAttributes: [{ Name: 'email', Value: username }] }); change('verify'); setNotice('Check your inbox for an email from SnowGlobe with your verification code.'); }
      if (mode === 'verify') { await cognito('ConfirmSignUp', { Username: username, ConfirmationCode: code.trim() }); change('signin'); setNotice('Email verified. You can now sign in.'); }
      if (mode === 'forgot') { await cognito('ForgotPassword', { Username: username }); change('reset'); setNotice('If your account has a verified email, a reset code has been sent.'); }
      if (mode === 'reset') { await cognito('ConfirmForgotPassword', { Username: username, ConfirmationCode: code.trim(), Password: password }); change('signin'); setNotice('Password updated. Sign in with your new password.'); }
    } catch (e) {
      if (e instanceof CognitoError && e.code === 'UserNotConfirmedException') { change('verify'); setNotice('Check your email for your SnowGlobe verification code.'); }
      else setError(e instanceof Error ? e.message : 'Something went wrong. Try again.');
    } finally { setBusy(false); }
  };
  const resend = async () => { setBusy(true); setError(''); setNotice(''); try { await cognito('ResendConfirmationCode', { Username: identity.trim() }); setNotice('A new SnowGlobe verification code was sent.'); } catch (e) { setError(e instanceof Error ? e.message : 'Unable to send code.'); } finally { setBusy(false); } };
  return <main className="auth-shell"><header><a className="brand" href="/">? SnowGlobe</a><a href="/">Back to home</a></header>
    <div className="auth-layout"><section className="auth-story"><div className="auth-orb" aria-hidden="true"><span>?</span></div><h2>Some moments deserve<br/><em>to last forever.</em></h2><p>Bring your favourite celebrations together in a private, interactive 3D memory.</p></section>
    <section className="auth-card"><small>YOUR PRIVATE MEMORIES</small><h2>{titles[mode]}</h2><p>{mode === 'signin' ? 'Sign in to create and revisit your memories.' : mode === 'signup' ? 'Create your SnowGlobe account.' : 'Enter the email associated with your account.'}</p>
    <form onSubmit={submit} className="stack"><label>{mode === 'signin' ? 'Email or username' : 'Email address'}<input type={mode === 'signin' ? 'text' : 'email'} autoComplete="username" required value={identity} onChange={e => setIdentity(e.target.value)} placeholder="you@example.com" /></label>
    {(mode === 'verify' || mode === 'reset') && <label>Verification code<input required autoComplete="one-time-code" inputMode="numeric" value={code} onChange={e => setCode(e.target.value)}/></label>}
    {(mode === 'signin' || mode === 'signup' || mode === 'reset') && <label>Password<input type="password" required minLength={mode === 'signin' ? undefined : 12} autoComplete={mode === 'signin' ? 'current-password' : 'new-password'} value={password} onChange={e => setPassword(e.target.value)} />{mode !== 'signin' && <small>At least 12 characters, uppercase, lowercase, a number and a symbol.</small>}</label>}
    {error && <p role="alert" className="auth-error">{error}</p>}{notice && <p role="status" className="auth-notice">{notice}</p>}
    <button className="gold" disabled={busy}>{busy ? 'Please wait?' : {signin:'Sign in',signup:'Create account',verify:'Verify email',forgot:'Send reset code',reset:'Update password'}[mode]}</button></form>
    <div className="auth-links">{mode === 'signin' ? <><button onClick={() => change('forgot')}>Forgot password?</button><button onClick={() => change('signup')}>Create an account</button></> : <><button onClick={() => change('signin')}>Back to sign in</button>{mode === 'verify' && <button type="button" disabled={busy || !identity} onClick={resend}>Resend code</button>}</>}</div></section></div>
    <footer>SnowGlobe ? Your celebrations, held privately.</footer></main>;
}
