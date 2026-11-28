// WibeMusic desktop shell (Electron): a native window over the local Hub — no browser.
// Services (Navidrome + Hub) are still started by the bundled `launcher.py`; this process only
// owns the window, the tray icon and the lifecycle. No server logic lives here.
//
// One window does the whole start: the animated splash is its first page, the app is the second. A second
// BrowserWindow for the splash would cost another renderer process (~40 MB) to say «Проверяем сервисы…».
const { app, BrowserWindow, Tray, Menu, shell, nativeImage, dialog, globalShortcut } = require('electron');
const { spawn } = require('node:child_process');
const http = require('node:http');
const path = require('node:path');
const fs = require('node:fs');

const HUB = 'http://127.0.0.1:8080';
// `?shell=1` — the web app hides its «открыть в браузере» hints (lib/embedded.ts);
// the user-agent mark is the second way to detect the shell.
const START_URL = `${HUB}/?shell=1`;
const UA_MARK = 'WibeMusicShell/1.0';

const isDebug = !app.isPackaged || process.env.HM_SHELL_DEBUG === '1';

let installRoot; // the installed folder: python/, launcher.py, hub/… (…/shell/win-unpacked → two up)
{
  const candidates = [];
  if (app.isPackaged) {
    const exeDir = path.dirname(app.getPath('exe')); // <app>\shell\win-unpacked
    candidates.push(path.resolve(exeDir, '..', '..'));
  }
  candidates.push(path.resolve(__dirname, '..')); // dev run: desktop/shell → desktop (the repo checkout)
  if (process.env.WIBEMUSIC_HOME) candidates.push(process.env.WIBEMUSIC_HOME);
  installRoot = candidates.find((c) => fs.existsSync(path.join(c, 'launcher.py'))) ?? candidates[0];
}

const pythonExe = process.env.WIBEMUSIC_PYTHON || path.join(installRoot, 'python', 'python.exe');
const launcher = path.join(installRoot, 'launcher.py');

let launcherProc = null;
let win = null;
let tray = null;
let stopRequested = false; // «Остановить»: the services must die with the shell
let splashVisible = false;
let appLoaded = false;

// Лог оболочки: всегда в файл (диагностика медиаклавиш и трея без DevTools), в консоль — только в debug.
let logFile = null;
try {
  const dir = path.join(process.env.LOCALAPPDATA || '', 'WibeMusic', 'logs');
  fs.mkdirSync(dir, { recursive: true });
  logFile = path.join(dir, 'shell.log');
} catch {
  logFile = null;
}

function log(...args) {
  const line = `${new Date().toISOString()} ${args.join(' ')}`;
  if (isDebug) console.log('[shell]', ...args);
  if (!logFile) return;
  try {
    if (fs.existsSync(logFile) && fs.statSync(logFile).size > 512 * 1024) fs.truncateSync(logFile, 0);
    fs.appendFileSync(logFile, `${line}
`);
  } catch {
    /* logging must never break the app */
  }
}

function pingHub(timeoutMs = 1200) {
  return new Promise((resolve) => {
    const req = http.get(`${HUB}/healthz`, { timeout: timeoutMs }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on('timeout', () => req.destroy());
    req.on('error', () => resolve(false));
  });
}

/** Poll /healthz until it answers or `seconds` pass; `onTick` gets 0..1 of the wait, for the splash bar. */
async function waitHub(seconds, onTick) {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) {
    if (await pingHub()) return true;
    onTick?.(1 - Math.max(0, end - Date.now()) / (seconds * 1000));
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** What the splash shows: a stage text, a 0..1 progress and which of the three dots is lit. */
function stage(text, progress, step) {
  if (win && !win.isDestroyed()) win.webContents.send('splash', { text, progress, step });
}

function spawnLauncher() {
  // launcher.py stays alive the whole session and restarts a crashed service itself;
  // `--no-browser` keeps it from also opening a system browser tab.
  launcherProc = spawn(pythonExe, [launcher, '--no-browser'], {
    cwd: installRoot,
    windowsHide: true,
    stdio: 'ignore',
  });
  launcherProc.on('exit', (code) => log('launcher exited', code));
}

/** `launcher.py --stop`: kills the services by pids.json, then the shell quits. */
function stopServices() {
  try {
    spawn(pythonExe, [launcher, '--stop'], { cwd: installRoot, windowsHide: true, stdio: 'ignore' });
  } catch (e) {
    log('stop failed', e);
  }
}

function createWindow() {
  win = new BrowserWindow({
    width: 1280,
    height: 800,
    minWidth: 960,
    minHeight: 600,
    backgroundColor: '#0b0b0b',
    show: false,
    title: 'WibeMusic',
    icon: path.join(installRoot, 'wibemusic.ico'),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false, // nothing here is typed into a dictionary
      backgroundThrottling: true, // a hidden window almost stops: playback keeps going, timers do not
    },
  });
  // The app menu is noise here: Ctrl+R works, F12 only in a debug build.
  win.setMenu(null);

  // The splash is a local file, the app is the Hub: everything else (Navidrome :4533, share links) goes to the
  // system browser.
  const ours = (url) => url.startsWith(`${HUB}/`) || url.startsWith('http://localhost:8080') || url.startsWith('file://');
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (ours(url)) return { action: 'allow' };
    shell.openExternal(url);
    return { action: 'deny' };
  });
  win.webContents.on('will-navigate', (e, url) => {
    if (!ours(url)) {
      e.preventDefault();
      shell.openExternal(url);
    }
  });

  if (isDebug) {
    win.webContents.on('before-input-event', (e, input) => {
      if (input.type === 'keyDown' && input.key === 'F12') win.webContents.toggleDevTools();
    });
  }
  win.webContents.on('render-process-gone', () => log('renderer gone'));
  win.webContents.on('did-fail-load', (_e, code, desc, url) => log('load failed', code, desc, url));

  // The window is worth showing the moment the splash has painted: the user sees the app starting, not a
  // grey rectangle and a delay.
  win.once('ready-to-show', () => {
    win.show();
    splashVisible = true;
  });
  win.webContents.on('did-finish-load', () => {
    if (appLoaded && win && !win.isDestroyed()) win.setTitle('WibeMusic');
  });
  win.on('closed', () => {
    win = null;
    // Without a tray the closed window is the only way back in: quit and take the services with it.
    if (!tray) stopEverything();
  });

  const loading = win.loadFile(path.join(__dirname, 'splash.html'));
  loading.catch((e) => log('splash failed', e));
  return loading;
}

/** Waits until the splash page itself is ready to receive `splash` messages. */
function splashReady() {
  return new Promise((resolve) => {
    if (!win || win.isDestroyed()) return resolve();
    if (!win.webContents.isLoading()) return resolve();
    win.webContents.once('did-finish-load', () => resolve());
    setTimeout(resolve, 1500); // a stuck splash must not block the boot
  });
}

async function openApp() {
  appLoaded = true;
  try {
    await win.loadURL(START_URL);
  } catch (e) {
    log('app load failed', e);
    dialog.showMessageBox(win, {
      type: 'error',
      title: 'WibeMusic',
      message: 'Приложение не открылось.',
      detail: 'Сервис отвечает, но страница не загрузилась. Журналы: %LOCALAPPDATA%\\WibeMusic\\logs',
      buttons: ['Ок'],
    });
  }
}

function showWindow() {
  if (!win || win.isDestroyed()) {
    boot();
    return;
  }
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

// --- плеер из системы: медиаклавиши и меню трея -------------------------------------------------
// Страница сама отдаёт состояние и принимает команды (web/src/lib/systemControls.ts); оболочка только
// спрашивает и зовёт — ни парсинга DOM, ни второй копии логики плеера.
let playerState = { playing: false, title: null, artist: null, hasTrack: false };

function askPlayer(expr) {
  const w = win;
  if (!w || w.isDestroyed() || w.webContents.isDestroyed()) return Promise.resolve(null);
  return w.webContents.executeJavaScript(expr, true).catch(() => null);
}

async function refreshPlayerState() {
  const raw = await askPlayer("window.__wibeState ? window.__wibeState() : null");
  if (!raw) return playerState;
  try {
    const next = JSON.parse(raw);
    const changed = next.playing !== playerState.playing || next.title !== playerState.title;
    playerState = next;
    if (changed) updateTray();
  } catch {
    /* страница ещё грузится */
  }
  return playerState;
}

function playerCommand(cmd, show = true) {
  if (show) showWindow();
  void askPlayer(`window.__wibeControl && window.__wibeControl(${JSON.stringify(cmd)}), 'ok'`);
  setTimeout(() => void refreshPlayerState(), 400);
}

function trackLabel() {
  if (!playerState.hasTrack) return 'Ничего не играет';
  const line = [playerState.artist, playerState.title].filter(Boolean).join(' — ');
  return line.length > 60 ? `${line.slice(0, 57)}…` : line;
}

function trayMenu() {
  const items = [
    { label: trackLabel(), enabled: false },
    { type: 'separator' },
    { label: playerState.playing ? 'Пауза' : 'Играть', enabled: playerState.hasTrack, click: () => playerCommand('toggle', false) },
    { label: 'Следующий трек', enabled: playerState.hasTrack, click: () => playerCommand('next', false) },
    { label: 'Предыдущий трек', enabled: playerState.hasTrack, click: () => playerCommand('prev', false) },
    { type: 'separator' },
    { label: 'Открыть', click: showWindow },
    { label: 'Остановить', click: stopEverything },
  ];
  return Menu.buildFromTemplate(items);
}

let trayTimer = null;

function updateTray() {
  if (!tray) return;
  tray.setToolTip(playerState.hasTrack ? `WibeMusic · ${trackLabel()}` : 'WibeMusic');
  tray.setContextMenu(trayMenu());
}

function registerMediaKeys() {
  // Медиаклавиши на клавиатуре/ноутбуке: работают, даже когда окно свёрнуто.
  const keys = { MediaPlayPause: 'toggle', MediaNextTrack: 'next', MediaPreviousTrack: 'prev' };
  let ok = 0;
  for (const [key, cmd] of Object.entries(keys)) {
    try {
      if (globalShortcut.register(key, () => playerCommand(cmd, false))) ok += 1;
    } catch (e) {
      log(`media key ${key} skipped: ${e.message}`);
    }
  }
  log(`media keys registered: ${ok}/3`);
  globalShortcut.register('CommandOrControl+Shift+Space', () => playerCommand('toggle', false));
  trayTimer = setInterval(() => void refreshPlayerState(), 2000);
}

function createTray() {
  const icon = nativeImage.createFromPath(path.join(installRoot, 'wibemusic.ico'));
  // No icon file (an older install, a stripped build): the tray is a bonus, it must not stop the app.
  if (icon.isEmpty()) {
    log('tray skipped: wibemusic.ico not found');
    return;
  }
  tray = new Tray(icon);
  tray.setToolTip('WibeMusic');
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'Открыть', click: showWindow },
    { label: 'Остановить', click: stopEverything },
  ]));
  tray.on('double-click', showWindow);
  updateTray();
}

function stopEverything() {
  stopRequested = true;
  stopServices();
  app.quit();
}

// Close = hide into the tray (the services keep playing); real exit — «Остановить» in the tray menu.
app.on('window-all-closed', () => {
  // nothing on purpose
});

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', showWindow);
}

async function boot() {
  const startedAt = Date.now();
  await createWindow();
  await splashReady();
  stage('Проверяем сервисы…', 0.05, 1);

  // Services already running (a previous start, an update)? — the app opens at once.
  const already = await pingHub();
  if (!already) {
    stage('Запускаем службы…', 0.15, 1);
    spawnLauncher();
    const ok = await waitHub(60, (t) => stage('Запускаем службы…', 0.15 + t * 0.55, 2));
    if (!ok) {
      stage('Службы не ответили', 1, 2);
      const r = await dialog.showMessageBox(win, {
        type: 'error',
        title: 'WibeMusic',
        message: 'Не удалось запустить службы за 60 секунд.',
        detail: 'Журналы: %LOCALAPPDATA%\\WibeMusic\\logs. Закрыть WibeMusic?',
        buttons: ['Закрыть', 'Подождать ещё'],
        defaultId: 0,
      });
      if (r.response === 0) {
        stopEverything();
        return;
      }
      stage('Ждём службы…', 0.7, 2);
      if (!(await waitHub(60, (t) => stage('Ждём службы…', 0.7 + t * 0.2, 2)))) {
        stopEverything();
        return;
      }
    }
  } else {
    stage('Службы уже работают', 0.85, 3);
  }

  stage('Открываем приложение…', 0.95, 3);
  await openApp();
  createTray();
  registerMediaKeys();
  setTimeout(() => void refreshPlayerState(), 1500);

  // A warm start can beat this: the splash would flash for 200 ms, which reads as a glitch.
  const shown = Date.now() - startedAt;
  if (splashVisible && shown < 900) await sleep(900 - shown);
  if (win && !win.isDestroyed()) {
    win.setTitle('WibeMusic');
    win.focus();
  }
}

app.whenReady().then(async () => {
  if (isDebug) Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: 'Вид', submenu: [{ role: 'reload' }, { role: 'toggleDevTools' }] },
  ]));
  else Menu.setApplicationMenu(null);
  await boot();
});

app.on('will-quit', () => {
  globalShortcut.unregisterAll();
  if (trayTimer) clearInterval(trayTimer);
});

app.on('before-quit', () => {
  if (launcherProc && !launcherProc.killed) {
    // The shell exits on its own (an update, a crash): the services it watched would be orphaned —
    // unless the user asked to stop everything explicitly (the tray's «Остановить» already did).
    if (!stopRequested) stopServices();
    launcherProc.kill();
  }
});
