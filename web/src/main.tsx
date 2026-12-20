import { lazy, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import { role } from './api';
import { logout } from './auth';
import './style.css';
const Home = lazy(() => import('./Home'));
const AuthPage = lazy(() => import('./AuthPage'));
const Page = lazy(() => location.pathname === '/viewer' || role === 'view' ? import('./Viewer') : import('./Portal'));
const cloudApp = !!document.querySelector('meta[name="cloud-app"]');
const signedIn = !!sessionStorage.getItem('snowglobe-access-token');
const params = new URLSearchParams(location.search);
const authRoute = location.pathname === '/signin' || location.pathname === '/signup';
const privateRoute = params.has('create') || params.has('library') || params.has('edit') || params.has('memory');
const nav = <header><a className="brand" href="/">✧ SnowGlobe</a><nav className="flex items-center gap-5"><a href="/?library">My Memories</a>{signedIn ? <button onClick={() => void logout()}>Sign out</button> : <a href="/signin">Sign in</a>}</nav></header>;
if (cloudApp && !role && !signedIn && privateRoute) {
  sessionStorage.setItem('snowglobe-return', location.pathname + location.search);
}
createRoot(document.getElementById('root')!).render(<Suspense fallback={<div className="notice">Opening SnowGlobe…</div>}>
  {cloudApp && !role && !signedIn && (authRoute || privateRoute) ? <AuthPage initial={location.pathname === '/signup' ? 'signup' : 'signin'} /> :
    cloudApp && !role && !signedIn && location.pathname !== '/viewer' ? <Home nav={nav} cloud /> :
    document.querySelector('meta[name="guest-only"]') && role !== 'view' && role !== 'add' ? <main className="page"><h2>SnowGlobe</h2><p>Open your private invitation or scan the organizer’s QR code to enter a memory.</p></main> : <Page />}
</Suspense>);
