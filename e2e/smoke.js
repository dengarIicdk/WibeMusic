// Дымовой прогон по экранам: открывает каждый маршрут в мок-режиме, собирает ошибки консоли и видимый текст.
// Запуск: electron.exe smoke.js > smoke.log
const { app, BrowserWindow } = require('electron');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const ROUTES = [
  '/', '/vibe', '/search', '/search?q=Ки', '/taste', '/library', '/playlists', '/downloads',
  '/assistant', '/upload', '/import', '/more', '/admin', '/admin/insights', '/admin/taste',
  '/admin/user/1', '/admin/user/1?tab=listening', '/admin/user/1?tab=taste', '/admin/user/1?tab=map',
  '/admin/user/1?tab=map&layout=cloud', '/admin/user/1?tab=mixes', '/admin/user/1?tab=waves',
  '/about', '/storage', '/backups', '/phone',
  '/artist/dz:1', '/album/dz:1:1', '/mix/1', '/catalog/genres', '/player',
];

app.commandLine.appendSwitch('enable-unsafe-swiftshader');
app.commandLine.appendSwitch('use-angle', 'swiftshader');

app.whenReady().then(async () => {
  const win = new BrowserWindow({ width: 1280, height: 900, show: false });
  // SMOKE_BASE=http://127.0.0.1:8080/?embedded=1 прогоняет тот же список по собранному приложению (локальный вход)
  const real = Boolean(process.env.SMOKE_BASE);
  if (!real) await win.webContents.session.cookies.set({ url: 'http://localhost:5173/', name: 'hm_session', value: 'mock' });
  const base = process.env.SMOKE_BASE || 'http://localhost:5173/?embedded=1';
  let errors = [];
  win.webContents.on('console-message', (e) => {
    const level = e.level ?? '';
    const msg = String(e.message ?? '');
    if (level === 'error' || level === 3 || /Uncaught|TypeError|is not a function|undefined is not/.test(msg)) {
      if (!/Security Warning|DevTools|unsafe-eval|Download the React/.test(msg)) errors.push(msg.slice(0, 200));
    }
  });

  for (const route of ROUTES) {
    errors = [];
    await win.loadURL(base + '#' + route);
    await sleep(1900);
    const info = await win.webContents.executeJavaScript(
      `JSON.stringify({
        len: document.body.innerText.length,
        canvas: !!document.querySelector('canvas'),
        head: document.body.innerText.replace(/\\s+/g, ' ').slice(0, 110),
      })`,
      true,
    );
    const bad = /Не удалось|Ошибка|Нет данных|недоступ|Не найдено/.test(info)
      ? '  ⚠ текст с ошибкой'
      : '';
    console.log(`${route.padEnd(42)} ${JSON.parse(info).len.toString().padStart(5)} симв.${JSON.parse(info).canvas ? ' [3D]' : ''}${errors.length ? '  ⚠ console: ' + errors[0] : ''}${bad}`);
  }
  app.quit();
});
