// Minimal bridge: the splash listens for progress updates from the main process. Sandboxed preload:
// only contextBridge and ipcRenderer are available here — no app, no fs, no secrets.
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('hmShell', {
  onSplash: (cb) => ipcRenderer.on('splash', (_e, data) => cb(data)),
});
