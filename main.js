const { app, BrowserWindow } = require('electron');
const path = require('path');
const { spawn } = require('child_process');

let mainWindow = null;
let pythonProcess = null;

function startBackend() {
  const isDev = process.env.NODE_ENV === 'development' || !app.isPackaged;
  
  // Resolve paths
  // In a venv on Windows, python is located at venv/Scripts/python.exe
  const pythonBin = path.join(__dirname, 'venv', 'Scripts', 'python.exe');
  const mainScript = path.join(__dirname, 'main.py');
  
  console.log(`[Electron] Resolving Python executable path: ${pythonBin}`);
  console.log(`[Electron] Spawning Python process with script: ${mainScript}`);
  
  if (require('fs').existsSync(pythonBin)) {
    pythonProcess = spawn(pythonBin, [mainScript], {
      cwd: __dirname,
      stdio: 'inherit' // pipe logs to terminal directly
    });
    console.log('[Electron] Python subprocess spawned successfully.');
  } else {
    console.error('[Electron] Python virtual environment not found! Please run python setup first.');
  }
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 800,
    title: "Butler Terminal",
    backgroundColor: '#070709',
    show: false, // Show window when ready to prevent flash
    webPreferences: {
      nodeIntegration: true,
      contextIsolation: false,
      webSecurity: false // Allow local websocket and fetch calls
    }
  });

  // Load React Dev Server or static files
  const isDev = !app.isPackaged;
  if (isDev) {
    mainWindow.loadURL('http://localhost:5173');
    // Open DevTools in dev mode
    mainWindow.webContents.openDevTools();
  } else {
    mainWindow.loadFile(path.join(__dirname, 'dist', 'index.html'));
  }

  mainWindow.once('ready-to-show', () => {
    mainWindow.show();
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

app.whenReady().then(() => {
  startBackend();
  // Wait 2.5 seconds for FastAPI to boot before launching window
  setTimeout(createWindow, 2500);

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('window-all-closed', () => {
  console.log('[Electron] Window closed. Terminating Python backend...');
  if (pythonProcess) {
    pythonProcess.kill('SIGINT');
  }
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
