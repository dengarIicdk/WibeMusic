import { lazy, Suspense, type ReactNode } from 'react';
import { setListeningAccount } from './lib/plays';
import { useCallback, useEffect, useState } from 'react';
import { ApiError, UNAUTHORIZED_EVENT, api, errorMessage, invalidateCache } from './api/client';
import type { MeOut } from './api/types';
import { MiniPlayer, PlayerSpacer } from './components/MiniPlayer';
import { Overlays } from './components/Overlays';
import { Sidebar, TabBar, type Tab } from './components/TabBar';
import { ErrorState, Spinner, cx } from './components/ui';
import { EMBEDDED, STANDALONE } from './lib/embedded';
import { hubEvents } from './lib/events';
import { restoreListening, stopListening } from './lib/listen';
import { useMotionRoot } from './lib/motion';
import { installSystemControls } from './lib/systemControls';
import { restoreWave } from './lib/wave';
import { resetStars } from './lib/stars';
import { startNotificationWatcher, stopNotificationWatcher } from './lib/notify';
import { SessionContext } from './lib/session';
import { matchPath, navigate, useRoute, type Route } from './lib/router';
import { startHotkeys, VolumeMirror } from './lib/hotkeys';
import { AlbumPage } from './pages/Album';
import { ArtistPage } from './pages/Artist';
import { CatalogGenresPage, GenrePage, CatalogPlaylistPage } from './pages/CatalogCollections';
// Heavy, rarely-first-opened screens are lazy chunks: they don't belong in the startup bundle.
const AdminPage = lazy(() => import('./pages/Admin').then((m) => ({ default: m.AdminPage })));
const AdminUserPage = lazy(() => import('./pages/AdminUser').then((m) => ({ default: m.AdminUserPage })));
const TasteMatrixPage = lazy(() => import('./pages/insights/Matrix').then((m) => ({ default: m.TasteMatrixPage })));
const InsightsOverviewPage = lazy(() => import('./pages/insights/Overview').then((m) => ({ default: m.InsightsOverviewPage })));
const MixDetailPage = lazy(() => import('./pages/insights/Recs').then((m) => ({ default: m.MixDetailPage })));
const WaveDetailPage = lazy(() => import('./pages/insights/Recs').then((m) => ({ default: m.WaveDetailPage })));
const TrackWeightPage = lazy(() => import('./pages/insights/Track').then((m) => ({ default: m.TrackWeightPage })));
const AssistantChatsPage = lazy(() => import('./pages/Assistant').then((m) => ({ default: m.AssistantChatsPage })));
const AssistantPage = lazy(() => import('./pages/Assistant').then((m) => ({ default: m.AssistantPage })));
const AssistantTaskPage = lazy(() => import('./pages/AssistantTask').then((m) => ({ default: m.AssistantTaskPage })));
const DownloadDetailPage = lazy(() => import('./pages/DownloadDetail').then((m) => ({ default: m.DownloadDetailPage })));
const DownloadsPage = lazy(() => import('./pages/Downloads').then((m) => ({ default: m.DownloadsPage })));
const ImportItemsPage = lazy(() => import('./pages/Import').then((m) => ({ default: m.ImportItemsPage })));
const ImportPage = lazy(() => import('./pages/Import').then((m) => ({ default: m.ImportPage })));
const ImportsPage = lazy(() => import('./pages/Import').then((m) => ({ default: m.ImportsPage })));
const AboutPage = lazy(() => import('./pages/About').then((m) => ({ default: m.AboutPage })));
const BackupsPage = lazy(() => import('./pages/Backups').then((m) => ({ default: m.BackupsPage })));
const StoragePage = lazy(() => import('./pages/Storage').then((m) => ({ default: m.StoragePage })));
const PhonePage = lazy(() => import('./pages/Phone').then((m) => ({ default: m.PhonePage })));
import { LibraryPage } from './pages/Library';
import { LibraryAlbumPage } from './pages/LibraryAlbum';
import { LoginPage } from './pages/Login';
import { ArtistsPage, LikedPage, NdAlbumPage, NdAlbumsPage, NdArtistPage, PlaylistPage } from './pages/MediaLibrary';
import { MixPage, TastePage } from './pages/Mix';
import { MorePage } from './pages/More';
import { NetPage } from './pages/Net';
import { StatsPage } from './pages/Stats';
import { PlayerPage } from './pages/Player';
import { PlaylistsPage } from './pages/Playlists';
import { SearchPage, searchTab } from './pages/Search';
import { SharePage } from './pages/Share';
import { UploadPage } from './pages/Upload';
import { VibePage } from './pages/Vibe';
import { HomePage } from './pages/Home';

type RouteDef = [pattern: string, tab: Tab | null, render: (p: Record<string, string>, r: Route) => ReactNode];

/** Screens of the standalone service (a plain browser, `STANDALONE`): inside the app they are its native ones, so
 * these routes don't exist there (an unknown route goes to the catalog). */
const STANDALONE_ROUTES: RouteDef[] = [
  ['/home', 'home', () => <HomePage />],
  ['/player', null, () => <PlayerPage />],
  ['/liked', 'library', () => <LikedPage />],
  ['/artists', 'library', () => <ArtistsPage />],
  ['/playlist/:id', 'library', (p) => <PlaylistPage key={p.id} id={p.id} />],
  ['/lib/albums', 'library', () => <NdAlbumsPage />],
  ['/lib/album/:id', 'library', (p) => <NdAlbumPage key={p.id} id={p.id} />],
  ['/lib/artist/:id', 'library', (p) => <NdArtistPage key={p.id} id={p.id} />],
];

/** Where an unknown or empty route goes. */
const START = '/vibe';

const ROUTES: RouteDef[] = [
  ...(STANDALONE ? STANDALONE_ROUTES : []),
  ['/search', 'search', (_, r) => <SearchPage initialQuery={r.query.get('q') ?? ''} initialTab={searchTab(r.query.get('tab'))} />],
  ['/artist/:ref', 'search', (p) => <ArtistPage key={p.ref} refId={p.ref} />],
  ['/album/:ref', 'search', (p) => <AlbumPage key={p.ref} refId={p.ref} />],
  ['/catalog/genres', 'vibe', () => <CatalogGenresPage />],
  ['/catalog/genre/:id', 'vibe', (p) => <GenrePage key={p.id} id={p.id} />],
  ['/catalog/playlist/:ref', 'vibe', (p) => <CatalogPlaylistPage key={p.ref} refId={p.ref} />],
  ['/mix/:id', 'search', (p) => <MixPage key={p.id} id={Number(p.id)} />],
  ['/taste', 'search', () => <TastePage />],
  ['/vibe', 'vibe', () => <VibePage />],
  ['/downloads', 'downloads', () => <DownloadsPage />],
  ['/downloads/:id', 'downloads', (p) => <DownloadDetailPage key={p.id} id={Number(p.id)} />],
  ['/library', 'library', (_, r) => <LibraryPage initialQuery={r.query.get('q') ?? ''} />],
  ['/library/album/:id', 'library', (p) => <LibraryAlbumPage key={p.id} id={Number(p.id)} />],
  ['/assistant', 'assistant', (_, r) => <AssistantPage chatId={Number(r.query.get('chat')) || null} />],
  ['/assistant/chats', 'assistant', () => <AssistantChatsPage />],
  ['/assistant/:id', 'assistant', (p) => <AssistantTaskPage key={p.id} id={Number(p.id)} />],
  ['/upload', 'more', () => <UploadPage />],
  ['/playlists', STANDALONE ? 'library' : 'more', () => <PlaylistsPage />],
  ['/import', 'more', () => <ImportsPage />],
  ['/import/:id', 'more', (p) => <ImportPage key={p.id} id={Number(p.id)} />],
  [
    '/import/:id/items',
    'more',
    (p, r) => (
      <ImportItemsPage
        key={r.full}
        id={Number(p.id)}
        collectionId={r.query.get('c') ? Number(r.query.get('c')) : undefined}
        match={r.query.get('match') ?? undefined}
        status={r.query.get('status') ?? undefined}
      />
    ),
  ],
  ['/more', 'more', () => <MorePage />],
  ['/net', 'more', () => <NetPage />],
  ['/about', 'more', () => <AboutPage />],
  ['/backups', 'more', () => <BackupsPage />],
  ['/storage', 'more', () => <StoragePage />],
  ['/phone', 'more', () => <PhonePage />],
  ['/stats', 'more', () => <StatsPage />],
  ['/admin', 'more', () => <AdminPage />],
  ['/admin/user/:id', 'more', (p) => <AdminUserPage key={p.id} id={Number(p.id)} />],
  ['/admin/insights', 'more', () => <InsightsOverviewPage />],
  ['/admin/taste', 'more', () => <TasteMatrixPage />],
  ['/admin/user/:id/track', 'more', (p) => <TrackWeightPage key={p.id} userId={Number(p.id)} />],
  ['/admin/mix/:id', 'more', (p) => <MixDetailPage key={p.id} id={Number(p.id)} />],
  ['/admin/wave/:sid', 'more', (p) => <WaveDetailPage key={p.sid} sid={p.sid} />],
  ['/share', null, () => <SharePage />],
];

const lastByTab: Partial<Record<Tab, string>> = {};

/** While a lazy screen chunk is loading. */
function PageFallback() {
  return (
    <div className="flex min-h-[50dvh] items-center justify-center">
      <Spinner className="text-accent" />
    </div>
  );
}

function resolve(route: Route): { tab: Tab | null; node: ReactNode } | null {
  for (const [pattern, tab, render] of ROUTES) {
    const params = matchPath(pattern, route.path);
    if (params) return { tab, node: render(params, route) };
  }
  return null;
}

export function App() {
  useMotionRoot(); // html[data-motion] — переключатель «Анимации» в «Ещё»
  // Медиаклавиши и трей: оболочка спрашивает window.__wibeState и зовёт window.__wibeControl
  useEffect(() => installSystemControls(), []);
  const [me, setMe] = useState<MeOut | null | undefined>(undefined);
  const [bootError, setBootError] = useState<string>();
  const route = useRoute();

  const boot = useCallback(() => {
    setBootError(undefined);
    api
      .me()
      .then(setMe)
      .catch((e) => {
        if (e instanceof ApiError && e.status === 401) setMe(null);
        else setBootError(errorMessage(e));
      });
  }, []);

  useEffect(boot, [boot]);

  useEffect(() => {
    const account = me?.id ?? null;
    setListeningAccount(account);
    restoreListening(account);
    restoreWave(account);
  }, [me]);

  useEffect(() => {
    const onUnauthorized = () => {
      invalidateCache();
      setMe(null);
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, []);

  // desktop keyboard shortcuts (Space / ↑↓ / «/») — once, for the whole app
  useEffect(() => startHotkeys(), []);

  useEffect(() => {
    if (!me) return;
    hubEvents.start();
    startNotificationWatcher();
    return () => {
      stopNotificationWatcher();
      hubEvents.stop();
    };
  }, [me]);

  // Unknown or empty route → the start screen.
  const resolved = resolve(route);
  // Each tab remembers where you were (Spotify-like); tapping the active tab goes to its root.
  if (resolved?.tab) lastByTab[resolved.tab] = route.full;
  useEffect(() => {
    if (me && !resolved) navigate(START, { replace: true });
  }, [me, resolved]);

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } catch {
      /* ignore: we drop the session anyway */
    }
    invalidateCache();
    stopListening();
    resetStars();
    setMe(null);
    navigate(START, { replace: true });
  }, []);

  if (me === undefined) {
    return (
      <div className="flex min-h-dvh flex-col items-center justify-center gap-4">
        {bootError ? (
          <ErrorState text={`Не удалось связаться с сервером. ${bootError}`} onRetry={boot} />
        ) : (
          <>
            <img src="/icons/icon.svg" alt="" width={72} height={72} className="rounded-2xl" />
            <Spinner className="text-accent" />
          </>
        )}
        <Overlays />
      </div>
    );
  }

  if (me === null) {
    return (
      <>
        <LoginPage onLogin={setMe} />
        <Overlays />
      </>
    );
  }

  // the full player covers the screen: no mini player and tab bar under it, so no room kept for them
  const fullPlayer = route.path === '/player';
  // the admin's analytics are wide (tables, two columns on a desktop)
  const wide = route.path.startsWith('/admin/');
  return (
    <SessionContext.Provider value={{ me, logout }}>
      <main className={cx('mx-auto min-h-dvh', wide ? 'max-w-6xl' : 'max-w-2xl', !EMBEDDED && 'md:ml-56 md:mr-0 md:max-w-none md:px-8', !fullPlayer && 'pb-[calc(var(--tabbar-h)+16px+env(safe-area-inset-bottom))]')}>
        <Suspense fallback={<PageFallback />}>
          {/* A key per path: a short fade between screens (CSS, disabled with prefers-reduced-motion). */}
          <div key={route.path} className="anim-fade">
            {resolved?.node}
          </div>
        </Suspense>
        {!fullPlayer && <PlayerSpacer />}
      </main>
      {!fullPlayer && (
        <>
          <MiniPlayer />
          <TabBar active={resolved?.tab ?? null} last={lastByTab} />
          <Sidebar active={resolved?.tab ?? null} last={lastByTab} />
        </>
      )}
      <Overlays />
      <VolumeMirror />
    </SessionContext.Provider>
  );
}
