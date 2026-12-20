import { useState, type FormEvent } from 'react';
import { cognito, signIn } from './auth';

type Mode = 'signin' | 'signup';
export default function AuthPage({ initial = 'signin' }: { initial?: Mode }) {
  const [mode, setMode] = useState<Mode>(initial);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const change = (next: Mode) => { setMode(next); setPassword(''); setError(''); setNotice(''); };
  const submit = async (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError(''); setNotice('');
    try {
      if (mode === 'signup') {
        await cognito('SignUp', { Username: username.trim(), Password: password });
        change('signin'); setNotice('Account created. Sign in to continue.');
      } else {
        await signIn(username.trim(), password);
        const destination = sessionStorage.getItem('snowglobe-return') || '/?library';
        sessionStorage.removeItem('snowglobe-return'); location.assign(destination);
      }
    } catch (e) { setError(e instanceof Error ? e.message : 'Something went wrong. Try again.'); }
    finally { setBusy(false); }
  };
  return <main className="auth-shell"><header><a className="brand" href="/">? SnowGlobe</a><a href="/">Back to home</a></header>
    <div className="auth-layout"><section className="auth-story"><div className="auth-orb" aria-hidden="true"><span>?</span></div><h2>Some moments deserve<br/><em>to last forever.</em></h2><p>Bring your favourite celebrations together in a private, interactive 3D memory.</p></section>
    <section className="auth-card"><small>YOUR PRIVATE MEMORIES</small><h2>{mode === 'signin' ? 'Welcome back.' : 'Make memories yours.'}</h2><p>{mode === 'signin' ? 'Sign in to create and revisit your memories.' : 'Create your SnowGlobe account.'}</p>
    <form onSubmit={submit} className="stack"><label>Username<input autoComplete="username" required value={username} onChange={e => setUsername(e.target.value)} /></label>
    <label>Password<input type="password" required minLength={mode === 'signup' ? 12 : undefined} autoComplete={mode === 'signin' ? 'current-password' : 'new-password'} value={password} onChange={e => setPassword(e.target.value)} />{mode === 'signup' && <small>At least 12 characters, uppercase, lowercase, a number and a symbol. Password recovery is not available, so keep it safe.</small>}</label>
    {error && <p role="alert" className="auth-error">{error}</p>}{notice && <p role="status" className="auth-notice">{notice}</p>}
    <button className="gold" disabled={busy}>{busy ? 'Please wait?' : mode === 'signin' ? 'Sign in' : 'Create account'}</button></form>
    <div className="auth-links"><button onClick={() => change(mode === 'signin' ? 'signup' : 'signin')}>{mode === 'signin' ? 'Create an account' : 'Back to sign in'}</button></div></section></div>
    <footer>SnowGlobe ? Your celebrations, held privately.</footer></main>;
}
