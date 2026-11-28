import type {
  AboutOut,
  AdminUserDetailOut,
  AdminUsersOut,
  AlbumCreateIn,
  AlbumMergeIn,
  AlbumOut,
  AlbumPatchIn,
  ArtistPageOut,
  CatalogArtist,
  CatalogGenresOut,
  CatalogPlaylistOut,
  GenrePlaylistsOut,
  AssistantConfirmIn,
  AssistantTaskOut,
  ChatBriefOut,
  ChatConfirmOut,
  ChatMessage,
  ChatOut,
  ChatSavedOut,
  ClearOut,
  DislikeIn,
  DislikeOut,
  DownloadBatchOut,
  DownloadIn,
  DownloadItemOut,
  ImportIn,
  ImportItemsOut,
  ImportOut,
  ImportStartIn,
  InviteIn,
  InviteOut,
  LibAlbumOut,
  LibTrackOut,
  ListenOut,
  LoginIn,
  MeOut,
  MixOut,
  MixSettingsIn,
  MixSettingsOut,
  MixTodayOut,
  BackupOut,
  BackupsOut,
  SavePreviewOut,
  LogOut,
  NetworkOut,
  OkOut,
  PasswordOut,
  PlayEventIn,
  PlayEventsOut,
  PlaylistAddIn,
  PlaylistOut,
  PlaylistPageOut,
  NdAlbumList,
  NdAlbumOut,
  NdArtistOut,
  NdArtistPageOut,
  NdHomeOut,
  NdLikedOut,
  ProviderSearchOut,
  RegisterIn,
  AuthOptionsOut,
  EmailCodeOut,
  EmailRegisterIn,
  RetryIn,
  SearchOut,
  SearchHistoryOut,
  SearchTracksOut,
  SoulseekStatusOut,
  SemanticOut,
  SuggestOut,
  StarIn,
  StarOut,
  StarredOut,
  TasteOnboardingOut,
  TrackOut,
  TrackPatchIn,
  TracksMoveIn,
  UploadCommitIn,
  UploadCommitOut,
  UploadOut,
  SmartAddOut,
  SmartNextIn,
  SmartOut,
  SmartStartIn,
  StorageOut,
  WaveNextIn,
  WaveOut,
  StatsOut,
  WaveStartIn,
  NetStatusOut,
  SourcesOut,
  WaveScriptsOut
} from './types';

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = 'ApiError';
  }
}

/** Fired when the server answers 401: the app switches to the login screen. */
export const UNAUTHORIZED_EVENT = 'hm:unauthorized';

function onUnauthorized(path: string) {
  if (!path.startsWith('/api/auth/login') && !path.startsWith('/api/auth/register') && !path.startsWith('/api/auth/email/')) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}

function detailToMessage(detail: unknown, status: number): string {
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc, msg, type}]
    const msgs = detail
      .map((d) => (d && typeof d === 'object' && 'msg' in d ? String((d as { msg: unknown }).msg) : ''))
      .filter(Boolean);
    if (msgs.length) return `Неверные данные: ${msgs.join('; ')}`;
  }
  if (status === 401) return 'Требуется вход';
  if (status === 403) return 'Нет доступа';
  if (status === 404) return 'Не найдено';
  if (status === 413) return 'Файл слишком большой';
  if (status === 429) return 'Слишком много запросов, попробуйте позже';
  if (status >= 500) return 'Ошибка сервера';
  return `Ошибка ${status}`;
}

async function errorFromResponse(res: Response): Promise<ApiError> {
  let detail: unknown;
  try {
    detail = ((await res.json()) as { detail?: unknown }).detail;
  } catch {
    /* not JSON */
  }
  return new ApiError(res.status, detailToMessage(detail, res.status));
}

type Query = Record<string, string | number | boolean | null | undefined>;

export function withQuery(path: string, query?: Query): string {
  if (!query) return path;
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v !== undefined && v !== null && v !== '') p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `${path}?${s}` : path;
}

interface RequestOpts {
  json?: unknown;
  form?: FormData;
  signal?: AbortSignal;
}

export async function request<T>(method: string, path: string, opts: RequestOpts = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' };
  let body: BodyInit | undefined;
  if (opts.json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.json);
  } else if (opts.form) {
    body = opts.form;
  }
  let res: Response;
  try {
    res = await fetch(path, { method, headers, body, credentials: 'include', signal: opts.signal });
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e;
    throw new ApiError(0, 'Нет связи с сервером');
  }
  if (res.status === 401) onUnauthorized(path);
  if (!res.ok) throw await errorFromResponse(res);
  if (res.status === 204) return undefined as T;
  const ct = res.headers.get('content-type') ?? '';
  if (!ct.includes('json')) return undefined as T;
  return (await res.json()) as T;
}

// Cache for GET pages (back navigation feels instant) and one request per path at a time.
const cache = new Map<string, { at: number; data: unknown }>();
const CACHE_TTL = 3 * 60 * 1000;
/** A page older than the TTL is still shown at once (and refreshed in the background) until this age. */
const CACHE_MAX = 30 * 60 * 1000;

/** The request of a path in flight: two components asking for the same page share one answer. */
const inflight = new Map<string, Promise<unknown>>();

function fetchShared<T>(path: string): Promise<T> {
  const running = inflight.get(path) as Promise<T> | undefined;
  if (running) return running;
  const p = request<T>('GET', path)
    .then((data) => {
      cache.set(path, { at: Date.now(), data });
      return data;
    })
    .finally(() => inflight.delete(path));
  inflight.set(path, p);
  return p;
}

/** Rejects with AbortError when `signal` fires, but lets the shared request finish: its answer lands in the cache
 * for the screen the user returns to, and a second caller of the same path still gets it. */
function abortable<T>(p: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) return p;
  if (signal.aborted) return Promise.reject(new DOMException('Aborted', 'AbortError'));
  return new Promise<T>((resolve, reject) => {
    const onAbort = () => reject(new DOMException('Aborted', 'AbortError'));
    signal.addEventListener('abort', onAbort, { once: true });
    p.then(
      (v) => {
        signal.removeEventListener('abort', onAbort);
        resolve(v);
      },
      (e) => {
        signal.removeEventListener('abort', onAbort);
        reject(e);
      },
    );
  });
}

export async function cachedGet<T>(path: string, signal?: AbortSignal, fresh = false): Promise<T> {
  const hit = cache.get(path);
  const age = hit ? Date.now() - hit.at : Infinity;
  if (!fresh && hit) {
    if (age < CACHE_TTL) return hit.data as T;
    if (age < CACHE_MAX) {
      fetchShared(path).catch(() => undefined); // stale-while-revalidate: the fresh page is ready for the next visit
      return hit.data as T;
    }
  }
  return abortable(fetchShared(path), signal);
}

export function peekCache<T>(path: string): T | undefined {
  const hit = cache.get(path);
  return hit && Date.now() - hit.at < CACHE_TTL ? (hit.data as T) : undefined;
}

export function invalidateCache(prefix = '') {
  for (const key of cache.keys()) if (key.startsWith(prefix)) cache.delete(key);
}

/** multipart POST via XMLHttpRequest to get upload progress (0..1). */
export function uploadWithProgress<T>(
  url: string,
  form: FormData,
  onProgress?: (fraction: number) => void,
  signal?: AbortSignal,
  method = 'POST',
): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(method, url);
    xhr.withCredentials = true;
    xhr.setRequestHeader('Accept', 'application/json');
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      let data: unknown;
      try {
        data = xhr.responseText ? JSON.parse(xhr.responseText) : undefined;
      } catch {
        data = undefined;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(data as T);
      } else {
        if (xhr.status === 401) onUnauthorized(url);
        const detail = data && typeof data === 'object' ? (data as { detail?: unknown }).detail : undefined;
        reject(new ApiError(xhr.status, detailToMessage(detail, xhr.status)));
      }
    };
    xhr.onerror = () => reject(new ApiError(0, 'Нет связи с сервером'));
    xhr.onabort = () => reject(new DOMException('Aborted', 'AbortError'));
    signal?.addEventListener('abort', () => xhr.abort());
    xhr.send(form);
  });
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message || 'Неизвестная ошибка';
  return 'Неизвестная ошибка';
}

export const isAbort = (e: unknown) => e instanceof DOMException && e.name === 'AbortError';

const enc = encodeURIComponent;

// --- typed endpoints ------------------------------------------------------------------------------

export const api = {
  // auth
  login: (body: LoginIn) => request<MeOut>('POST', '/api/auth/login', { json: body }),
  logout: () => request<OkOut>('POST', '/api/auth/logout'),
  me: (signal?: AbortSignal) => request<MeOut>('GET', '/api/auth/me', { signal }),
  register: (body: RegisterIn) => request<MeOut>('POST', '/api/auth/register', { json: body }),
  authOptions: (signal?: AbortSignal) => request<AuthOptionsOut>('GET', '/api/auth/options', { signal }),
  emailCode: (body: { email: string }) => request<EmailCodeOut>('POST', '/api/auth/email/code', { json: body }),
  emailRegister: (body: EmailRegisterIn) => request<MeOut>('POST', '/api/auth/email/register', { json: body }),
  unlinkGoogle: () => request<MeOut>('DELETE', '/api/auth/google/link'),

  // admin
  adminUsers: (signal?: AbortSignal) => request<AdminUsersOut>('GET', '/api/admin/users', { signal }),
  adminUser: (id: number, signal?: AbortSignal) => request<AdminUserDetailOut>('GET', `/api/admin/users/${id}`, { signal }),
  invites: (signal?: AbortSignal) => request<InviteOut[]>('GET', '/api/admin/invites', { signal }),
  createInvite: (body: InviteIn) => request<InviteOut>('POST', '/api/admin/invites', { json: body }),
  deleteInvite: (id: number) => request<OkOut>('DELETE', `/api/admin/invites/${id}`),

  soulseekStatus: (search = false, signal?: AbortSignal) =>
    request<SoulseekStatusOut>('GET', withQuery('/api/system/soulseek', { search: search ? 'true' : undefined }), { signal }),

  // «Ещё»: о приложении и диагностика
  about: (signal?: AbortSignal) => request<AboutOut>('GET', '/api/system/about', { signal }),
  log: (name: string, signal?: AbortSignal) => request<LogOut>('GET', `/api/system/logs/${enc(name)}`, { signal }),
  diagnostics: async (signal?: AbortSignal): Promise<string> => {
    const res = await fetch('/api/system/diagnostics', { credentials: 'include', signal });
    if (!res.ok) throw new Error('Не удалось получить диагностику');
    return res.text();
  },

  // «Ещё»: резервные копии базы
  backups: (signal?: AbortSignal) => request<BackupsOut>('GET', '/api/system/backups', { signal }),
  createBackup: () => request<BackupOut>('POST', '/api/system/backups'),
  // Сохранение в один .zip: ссылка на скачивание (куки уходят с навигацией) и потоковая загрузка архива
  exportSaveUrl: (withAudio: boolean) => `/api/system/save/export?with_audio=${withAudio ? 1 : 0}`,
  previewSave: (file: File) => {
    const form = new FormData();
    form.append('body', file, file.name);
    return request<SavePreviewOut>('POST', '/api/system/save/preview', { form });
  },
  importSave: (file: File, mode: 'replace' | 'merge') => {
    const form = new FormData();
    form.append('body', file, file.name);
    return request<{ ok: boolean; message: string }>('POST', `/api/system/save/import?mode=${mode}`, { form });
  },
  restoreBackup: (name: string) =>
    request<{ ok: boolean; message: string; previous: string }>('POST', `/api/system/backups/${enc(name)}/restore`),

  // «Ещё»: хранилище
  storage: (signal?: AbortSignal) => request<StorageOut>('GET', '/api/system/storage', { signal }),
  saveStorage: (body: { music_root?: string; folders?: string[] }) =>
    request<StorageOut>('POST', '/api/system/storage', { json: body }),
  rescan: () => request<{ ok: boolean; message: string }>('POST', '/api/system/library/rescan'),
  restart: () => request<{ ok: boolean; message: string }>('POST', '/api/system/restart'),

  // «Ещё»: с телефона (LAN-режим и удалённый адрес)
  network: (signal?: AbortSignal) => request<NetworkOut>('GET', '/api/system/network', { signal }),
  saveNetwork: (body: { lan?: boolean; public_url?: string }) =>
    request<NetworkOut>('POST', '/api/system/network', { json: body }),
  revealPassword: () => request<PasswordOut>('POST', '/api/system/network/password'),

  // search / catalog
  // `scope=library` — офлайн-режим: только своя библиотека, без единого запроса к каталогу
  search: (q: string, signal?: AbortSignal, scope?: 'library') =>
    cachedGet<SearchOut>(withQuery('/api/search', { q, scope }), signal),
  searchHistory: (signal?: AbortSignal) => request<SearchHistoryOut>('GET', '/api/search/history', { signal }),
  rememberSearch: (query: string) => request<OkOut>('POST', '/api/search/history', { json: { query } }),
  clearSearchHistory: () => request<OkOut>('DELETE', '/api/search/history'),
  // more tracks of the same search, from `offset` (`SearchOut.tracks_next`, then `next_offset`)
  searchTracks: (q: string, offset: number, signal?: AbortSignal) =>
    cachedGet<SearchTracksOut>(withQuery('/api/search/tracks', { q, offset }), signal),
  /** The field's dropdown: library titles, the user's own queries and cached catalog artists — no network on the Hub. */
  suggest: (q: string, signal?: AbortSignal) =>
    cachedGet<SuggestOut>(withQuery('/api/search/suggest', { q }), signal),
  /** Songs of the library closest in meaning to the query (`embedder /text`); never fails, may be unavailable. */
  semantic: (q: string, signal?: AbortSignal) =>
    cachedGet<SemanticOut>(withQuery('/api/search/semantic', { q }), signal),
  /** `group`: only the regular sources, or only re-uploads by small channels (slower). */
  searchProviders: (q: string, signal?: AbortSignal, group?: 'sources' | 'reuploads') =>
    cachedGet<ProviderSearchOut>(withQuery('/api/search/providers', { q, group }), signal),
  artist: (ref: string, signal?: AbortSignal, fresh = false) =>
    cachedGet<ArtistPageOut>(`/api/catalog/artist/${enc(ref)}`, signal, fresh),
  artistRelated: (ref: string, signal?: AbortSignal) =>
    cachedGet<CatalogArtist[]>(`/api/catalog/artist/${enc(ref)}/related`, signal),
  artistRadio: (ref: string, signal?: AbortSignal) =>
    cachedGet<TrackOut[]>(`/api/catalog/artist/${enc(ref)}/radio`, signal),
  catalogGenres: (signal?: AbortSignal) => cachedGet<CatalogGenresOut>('/api/catalog/genres', signal),
  genrePlaylists: (id: string, signal?: AbortSignal) =>
    cachedGet<GenrePlaylistsOut>(`/api/catalog/genres/${enc(id)}/playlists`, signal),
  catalogPlaylist: (ref: string, signal?: AbortSignal) =>
    cachedGet<CatalogPlaylistOut>(`/api/catalog/playlist/${enc(ref)}`, signal),
  album: (ref: string, signal?: AbortSignal, fresh = false) =>
    cachedGet<AlbumOut>(`/api/catalog/album/${enc(ref)}`, signal, fresh),

  // listening before download: picks the file (may take seconds), `stream_url` plays it
  listen: (ref: string, signal?: AbortSignal) => request<ListenOut>('GET', withQuery('/api/listen', { ref }), { signal }),
  // the catalog tracks on screen, top first: the Hub picks their files in the background (replaces the last list)
  listenPrefetch: (refs: string[]) => request<{ queued: number }>('POST', '/api/listen/prefetch', { json: { refs } }),

  // downloads
  download: (body: DownloadIn, signal?: AbortSignal) => request<DownloadBatchOut>('POST', '/api/downloads', { json: body, signal }),
  downloads: (status?: string, limit = 100, signal?: AbortSignal) =>
    request<DownloadItemOut[]>('GET', withQuery('/api/downloads', { status, limit }), { signal }),
  downloadItem: (id: number, signal?: AbortSignal) =>
    request<DownloadItemOut>('GET', `/api/downloads/${id}`, { signal }),
  retry: (id: number, body: RetryIn = {}) =>
    request<DownloadItemOut>('POST', `/api/downloads/items/${id}/retry`, { json: body }),
  cancel: (id: number) => request<DownloadItemOut>('POST', `/api/downloads/items/${id}/cancel`),
  /** Убрать запись из списка (не «отменить»): у ненайденной песни нет ни файла, ни очереди. */
  dismissDownload: (id: number) => request<{ removed: number; id: number }>('POST', `/api/downloads/items/${id}/dismiss`),
  dismissDownloads: (ids: number[]) => request<{ removed: number; skipped: number }>('POST', '/api/downloads/dismiss', { json: { ids } }),
  clearDownloads: () => request<ClearOut>('POST', '/api/downloads/clear'),

  // library
  libAlbums: (q: string, offset = 0, limit = 50, signal?: AbortSignal) =>
    request<LibAlbumOut[]>('GET', withQuery('/api/library/albums', { q, offset, limit }), { signal }),
  libAlbum: (id: number, signal?: AbortSignal) => request<LibAlbumOut>('GET', `/api/library/albums/${id}`, { signal }),
  createAlbum: (body: AlbumCreateIn) => request<LibAlbumOut>('POST', '/api/library/albums', { json: body }),
  patchAlbum: (id: number, body: AlbumPatchIn) =>
    request<LibAlbumOut>('PATCH', `/api/library/albums/${id}`, { json: body }),
  setAlbumCover: (id: number, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<LibAlbumOut>('PUT', `/api/library/albums/${id}/cover`, { form });
  },
  mergeAlbums: (body: AlbumMergeIn) => request<LibAlbumOut>('POST', '/api/library/albums/merge', { json: body }),
  moveTracks: (body: TracksMoveIn) => request<LibAlbumOut>('POST', '/api/library/tracks/move', { json: body }),
  patchTrack: (id: number, body: TrackPatchIn) =>
    request<LibTrackOut>('PATCH', `/api/library/tracks/${id}`, { json: body }),
  deleteTrack: (id: number) => request<OkOut>('DELETE', `/api/library/tracks/${id}`),
  star: (body: StarIn, signal?: AbortSignal) => request<StarOut>('POST', '/api/star', { json: body, signal }),
  starred: (signal?: AbortSignal) => request<StarredOut>('GET', '/api/starred', { signal }),

  // listening data for mixes: player events, «Не нравится»
  playEvents: (events: PlayEventIn[], expectedUserId?: number) => request<PlayEventsOut>('POST', '/api/plays/events', { json: { events, expected_user_id: expectedUserId } }),
  dislikes: (signal?: AbortSignal) => request<DislikeOut[]>('GET', '/api/dislikes', { signal }),
  dislike: (body: DislikeIn) => request<DislikeOut>('POST', '/api/dislikes', { json: body }),
  undislike: (q: { ref?: string | null; nd_song_id?: string | null; artist_ref?: string | null }) =>
    request<{ removed: number }>('DELETE', withQuery('/api/dislikes', q)),

  // «Микс дня» and the taste onboarding
  mixToday: (signal?: AbortSignal) => request<MixTodayOut>('GET', '/api/mixes/today', { signal }),
  mix: (id: number, signal?: AbortSignal) => request<MixOut>('GET', `/api/mixes/${id}`, { signal }),
  mixSettings: (body: MixSettingsIn) => request<MixSettingsOut>('PUT', '/api/mixes/settings', { json: body }),
  rebuildMix: () => request<{ queued: boolean }>('POST', '/api/mixes/rebuild', { json: {} }),
  statsSummary: (days: number, signal?: AbortSignal) =>
    request<StatsOut>('GET', withQuery('/api/stats/summary', { days }), { signal }),
  waveScripts: (signal?: AbortSignal) => request<WaveScriptsOut>('GET', '/api/wave/scripts', { signal }),
  netStatus: (signal?: AbortSignal) => request<NetStatusOut>('GET', '/api/net/status', { signal }),
  // /healthz без авторизации: нужен только список источников, которые Hub уже отложил
  sourceHealth: (signal?: AbortSignal) =>
    request<{ sources?: Record<string, string>; apk?: boolean }>('GET', '/healthz', { signal }),
  netProxy: (proxy: string, hosts: string) =>
    request<NetStatusOut>('POST', '/api/net/proxy', { json: { proxy, hosts } }),
  netSources: (signal?: AbortSignal) => request<SourcesOut>('GET', '/api/net/sources', { signal }),
  netSaveSources: (items: { name: string; enabled?: boolean; proxy?: string }[], order?: string[]) =>
    request<SourcesOut>('POST', '/api/net/sources', { json: { items, order } }),
  netResetSources: () => request<SourcesOut>('POST', '/api/net/sources/reset'),
  tasteOnboarding: (q?: string, signal?: AbortSignal) =>
    request<TasteOnboardingOut>('GET', withQuery('/api/taste/onboarding', { q }), { signal }),
  pickArtists: (artist_refs: string[]) => request<MixSettingsOut>('POST', '/api/taste/artists', { json: { artist_refs } }),

  // «Моя волна»
  smartStart: (body: SmartStartIn) => request<SmartOut>('POST', '/api/smart-shuffle/start', { json: body }),
  smartNext: (id: string, body: SmartNextIn) => request<SmartOut>('POST', `/api/smart-shuffle/${encodeURIComponent(id)}/next`, { json: body }),
  smartHide: (id: string, body: { ref?: string | null; nd_song_id?: string | null }) =>
    request<{ ok: boolean }>('POST', `/api/smart-shuffle/${encodeURIComponent(id)}/hide`, { json: body }),
  smartAdd: (id: string, body: { ref?: string | null; nd_song_id?: string | null }) =>
    request<SmartAddOut>('POST', `/api/smart-shuffle/${encodeURIComponent(id)}/add`, { json: body }),
  waveStart: (body: WaveStartIn) => request<WaveOut>('POST', '/api/wave/start', { json: body }),
  waveNext: (id: string, body: WaveNextIn) => request<WaveOut>('POST', `/api/wave/${encodeURIComponent(id)}/next`, { json: body }),

  // uploads
  uploads: (status = 'uploaded', signal?: AbortSignal) =>
    request<UploadOut[]>('GET', withQuery('/api/uploads', { status }), { signal }),
  uploadFiles: (files: File[], onProgress?: (f: number) => void, signal?: AbortSignal) => {
    const form = new FormData();
    for (const f of files) form.append('files', f, f.name);
    return uploadWithProgress<UploadOut[]>('/api/uploads', form, onProgress, signal);
  },
  deleteUpload: (id: number) => request<OkOut>('DELETE', `/api/uploads/${id}`),
  commitUploads: (payload: UploadCommitIn, cover?: File | null) => {
    const form = new FormData();
    form.append('payload', JSON.stringify(payload));
    if (cover) form.append('cover', cover, cover.name);
    return request<UploadCommitOut>('POST', '/api/uploads/commit', { form });
  },

  // playlists
  playlists: (signal?: AbortSignal) => request<PlaylistOut[]>('GET', '/api/playlists', { signal }),
  createPlaylist: (name: string) => request<PlaylistOut>('POST', '/api/playlists', { json: { name } }),
  addToPlaylist: (id: string, body: PlaylistAddIn) =>
    request<OkOut>('POST', `/api/playlists/${enc(id)}/add`, { json: body }),
  playlist: (id: string, signal?: AbortSignal) => request<PlaylistPageOut>('GET', `/api/playlists/${enc(id)}`, { signal }),
  removeFromPlaylist: (id: string, indexes: number[]) =>
    request<OkOut>('POST', `/api/playlists/${enc(id)}/remove`, { json: { indexes } }),
  deletePlaylist: (id: string) => request<OkOut>('DELETE', `/api/playlists/${enc(id)}`),

  // the Navidrome library (a browser shows it; the app has it natively)
  ndHome: (signal?: AbortSignal) => request<NdHomeOut>('GET', '/api/nd/home', { signal }),
  ndLiked: (signal?: AbortSignal) => request<NdLikedOut>('GET', '/api/nd/liked', { signal }),
  ndArtists: (signal?: AbortSignal) => cachedGet<NdArtistOut[]>('/api/nd/artists', signal),
  ndArtist: (id: string, signal?: AbortSignal) => request<NdArtistPageOut>('GET', `/api/nd/artists/${enc(id)}`, { signal }),
  ndAlbum: (id: string, signal?: AbortSignal) => request<NdAlbumOut>('GET', `/api/nd/albums/${enc(id)}`, { signal }),
  ndAlbums: (type: NdAlbumList, offset = 0, size = 50, signal?: AbortSignal) =>
    request<NdAlbumOut[]>('GET', withQuery('/api/nd/albums', { type, offset, size }), { signal }),

  // imports from music services
  imports: (signal?: AbortSignal) => request<ImportOut[]>('GET', '/api/imports', { signal }),
  createImport: (body: ImportIn) => request<ImportOut>('POST', '/api/imports', { json: body }),
  importSpotify: (files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append('files', file);
    return request<ImportOut>('POST', '/api/imports/spotify', { form });
  },
  importGet: (id: number, signal?: AbortSignal) => request<ImportOut>('GET', `/api/imports/${id}`, { signal }),
  importItems: (id: number, q: { collection_id?: number; status?: string; match?: string; offset?: number; limit?: number }, signal?: AbortSignal) =>
    request<ImportItemsOut>('GET', withQuery(`/api/imports/${id}/items`, q), { signal }),
  importStart: (id: number, body: ImportStartIn) => request<ImportOut>('POST', `/api/imports/${id}/start`, { json: body }),
  importDownloadAll: (id: number) => request<ImportOut>('POST', `/api/imports/${id}/download_all`),
  importSync: (id: number) => request<ImportOut>('POST', `/api/imports/${id}/sync`),
  importForgetToken: (id: number) => request<ImportOut>('DELETE', `/api/imports/${id}/token`),
  importCancel: (id: number) => request<ImportOut>('POST', `/api/imports/${id}/cancel`),
  importDelete: (id: number) => request<OkOut>('DELETE', `/api/imports/${id}`),
  importPick: (itemId: number) => request<{ download_item_id: number }>('POST', `/api/imports/items/${itemId}/pick`),
  importSkip: (itemId: number) => request<OkOut>('POST', `/api/imports/items/${itemId}/skip`),

  // assistant
  assistantTask: (id: number, signal?: AbortSignal) =>
    request<AssistantTaskOut>('GET', `/api/assistant/tasks/${id}`, { signal }),
  assistantConfirm: (id: number, body: AssistantConfirmIn) =>
    request<AssistantTaskOut>('POST', `/api/assistant/tasks/${id}/confirm`, { json: body }),
  chat: (messages: ChatMessage[], chatId: number | null, images: Blob[] = [], signal?: AbortSignal) => {
    if (!images.length) return request<ChatOut>('POST', '/api/assistant/chat', { json: { messages, chat_id: chatId }, signal });
    const form = new FormData();
    form.append('messages', JSON.stringify(messages));
    if (chatId) form.append('chat_id', String(chatId));
    images.forEach((img, i) => form.append('images', img, img instanceof File ? img.name : `screenshot-${i + 1}.png`));
    return request<ChatOut>('POST', '/api/assistant/chat', { form, signal });
  },
  chatConfirm: (taskId: number, confirm_token: string, chatId: number | null) =>
    request<ChatConfirmOut>('POST', `/api/assistant/chat/${taskId}/confirm`, { json: { confirm_token, chat_id: chatId } }),
  chatDismiss: (taskId: number, chatId: number | null) =>
    request<OkOut>('POST', `/api/assistant/chat/${taskId}/dismiss`, { json: { chat_id: chatId } }),
  chats: (signal?: AbortSignal) => request<ChatBriefOut[]>('GET', '/api/assistant/chats', { signal }),
  savedChat: (id: number, signal?: AbortSignal) => request<ChatSavedOut>('GET', `/api/assistant/chats/${id}`, { signal }),
  deleteChat: (id: number) => request<OkOut>('DELETE', `/api/assistant/chats/${id}`),
};

export const libraryCoverUrl = (albumId: number, size = 300, bust?: string | number) =>
  withQuery(`/api/library/albums/${albumId}/cover`, { size, v: bust });

/** Audio of a catalog track for `<audio src>`; the Hub picks the file on the first request if needed.
 * `full=1` forbids a 30 s source preview: a track no source has whole does not play at all (`404`) instead of
 * sounding like a short excerpt with a «превью 30 сек» label. */
export const listenStreamUrl = (ref: string) => withQuery('/api/listen/stream', { ref, full: '1' });

export const uploadCoverUrl = (uploadId: number) => `/api/uploads/${uploadId}/cover`;
