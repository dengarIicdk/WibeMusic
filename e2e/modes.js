const { app, BrowserWindow } = require('electron');
const path = require('node:path');
const fs = require('node:fs');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const OUT = process.env.E2E_OUT || path.join(__dirname, 'out');
const BASE = process.env.E2E_BASE || 'http://127.0.0.1:8080/';

async function js(win, code) {
  try {
    return await win.webContents.executeJavaScript(code, true);
  } catch (e) {
    console.log('JS FAIL:', code.slice(0, 50), '->', String(e.message).slice(0, 90));
    return null;
  }
}

app.whenReady().then(async () => {
  const win = new BrowserWindow({ width: 1280, height: 900, show: true, backgroundColor: '#0b0b0b' });
  const errors = [];
  win.webContents.on('console-message', (e) => {
    const m = String(e.message ?? '');
    if ((e.level === 'error' || e.level === 3) && !/DevTools|Security Warning/.test(m)) errors.push(m.slice(0, 150));
  });
  await win.loadURL(`${BASE}#/more`);
  await sleep(1500);
  await js(win, "localStorage.setItem('hm-motion','on'); 'ok'");
  await win.loadURL(`${BASE}#/vibe`);
  await sleep(3500);

  const chips = await js(win, "[...document.querySelectorAll('[role=option]')].map(n => n.innerText.split('\\n').join(' | '))");
  console.log('chips:', JSON.stringify(chips));
  fs.writeFileSync(path.join(OUT, 'modes-idle.png'), (await win.webContents.capturePage()).toPNG());

  const tapped = await js(win, "(function(){var b=[...document.querySelectorAll('[role=option]')].find(function(n){return n.innerText.indexOf('Латиница')>=0});if(!b)return false;b.click();return true})()");
  console.log('tapped:', tapped);
  await sleep(12000);
  const state = await js(win, "(function(){var h=document.querySelector('.vibe-hero');var d=document.querySelector('.vibe-drive');return JSON.stringify({hero:h?h.innerText.split('\\n')[0]:null,drive:d?d.dataset.playing:null,active:[...document.querySelectorAll('[role=option]')].filter(function(n){return n.getAttribute('aria-selected')==='true'}).map(function(n){return n.innerText.split('\\n').join(' | ')}),tail:document.body.innerText.slice(-120).split('\\n').join(' | ')})})()");
  console.log('after tap:', state);
  fs.writeFileSync(path.join(OUT, 'modes-latin.png'), (await win.webContents.capturePage()).toPNG());

  await win.loadURL(`${BASE}#/net`);
  await sleep(8000);
  const net = await js(win, "(function(){return JSON.stringify({verdict:(document.body.innerText.match(/^(Всё быстро|Не отвечают.*|Медленно.*)$/m)||[])[0],rows:[...document.querySelectorAll('li')].map(function(n){return n.innerText.split('\\n').join(' ')}).filter(function(t){return /мс|не отвечает|Timeout/.test(t)}),hasProxyField:!!document.querySelector('#proxy-url')})})()");
  console.log('net:', net);
  fs.writeFileSync(path.join(OUT, 'net.png'), (await win.webContents.capturePage()).toPNG());
  console.log('errors:', errors.length ? errors : 'нет');
  app.quit();
});
