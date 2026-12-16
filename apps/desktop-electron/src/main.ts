/**
 * AutoCompute Electron main process.
 *
 * Responsibilities:
 * - Main app window (React UI) + transparent always-on-top Takeover Plane.
 * - Spawn/supervise the Python macOS sidecar daemon (local-daemon).
 * - Hardware takeover signals: plane hover (renderer IPC), plane click,
 *   global panic hotkey (Cmd/Ctrl+Shift+Space) and Esc double-tap. All of
 *   them write a JSON line to the sidecar's stdin, which trips the daemon's
 *   local takeover lock immediately — before any cloud round-trip.
 */

import { spawn, type ChildProcess } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";

import {
  BrowserWindow,
  Menu,
  Tray,
  app,
  globalShortcut,
  ipcMain,
  nativeImage,
  screen,
} from "electron";

let mainWindow: BrowserWindow | null = null;
let planeWindow: BrowserWindow | null = null;
let tray: Tray | null = null;
let sidecar: ChildProcess | null = null;
let lastEscapeAt = 0;

function repoRoot(): string {
  // dist/ lives at apps/desktop-electron/dist -> repo root is ../../..
  return path.resolve(__dirname, "../../..");
}

function resolveSidecarPython(): string {
  const configured = process.env.AUTOCOMPUTE_DAEMON_PYTHON;
  if (configured) return configured;
  const venvPython = path.join(repoRoot(), ".venv", "bin", "python");
  return existsSync(venvPython) ? venvPython : "python3";
}

function spawnSidecar(): void {
  if (sidecar) return;
  const python = resolveSidecarPython();
  const daemonPath = path.join(repoRoot(), "apps", "local-daemon");
  const protocolPath = path.join(repoRoot(), "packages", "protocol", "python");
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    PYTHONPATH: `${daemonPath}:${protocolPath}${process.env.PYTHONPATH ? `:${process.env.PYTHONPATH}` : ""}`,
    AUTOCOMPUTE_WORKSPACE: process.env.AUTOCOMPUTE_WORKSPACE ?? path.join(app.getPath("home"), "AIWorkspace"),
  };
  sidecar = spawn(python, ["-m", "autocompute_daemon.main"], {
    cwd: repoRoot(),
    env,
    stdio: ["pipe", "inherit", "inherit"],
  });
  sidecar.on("exit", (code) => {
    process.stderr.write(`[autocompute] python sidecar exited (${code})\n`);
    sidecar = null;
  });
}

function signalTakeover(reason: "hover" | "panic" | "voice" | "click"): void {
  const line = `${JSON.stringify({ type: "takeover", reason, at: Date.now() })}\n`;
  try {
    sidecar?.stdin?.write(line);
  } catch {
    /* sidecar absent (UI-only dev mode): takeover still surfaces in the UI */
  }
  mainWindow?.webContents.send("autocompute:takeover", reason);
  planeWindow?.webContents.send("autocompute:takeover", reason);
}

function createMainWindow(): BrowserWindow {
  const win = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 900,
    minHeight: 600,
    title: "AutoCompute",
    backgroundColor: "#0b1220",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  const devUrl = process.env.AUTOCOMPUTE_UI_URL;
  if (devUrl) {
    void win.loadURL(devUrl);
  } else {
    const uiFile = path.join(repoRoot(), "apps", "desktop-ui", "dist", "index.html");
    void win.loadFile(uiFile);
  }
  win.on("closed", () => {
    mainWindow = null;
  });
  return win;
}

function createTakeoverPlane(): BrowserWindow {
  const { width } = screen.getPrimaryDisplay().workAreaSize;
  const win = new BrowserWindow({
    width,
    height: 64,
    x: 0,
    y: 0,
    frame: false,
    transparent: true,
    hasShadow: false,
    focusable: false,
    skipTaskbar: true,
    fullscreenable: false,
    resizable: false,
    movable: false,
    alwaysOnTop: true,
    show: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  win.setAlwaysOnTop(true, "screen-saver");
  // Clicks pass through to the app beneath, but mousemove is forwarded to
  // the plane renderer so hover detection still fires within milliseconds.
  win.setIgnoreMouseEvents(true, { forward: true });
  const planeFile = path.join(__dirname, "../src/takeover-plane.html");
  void win.loadFile(planeFile);
  win.on("closed", () => {
    planeWindow = null;
  });
  return win;
}

function createTray(): void {
  tray = new Tray(nativeImage.createEmpty());
  tray.setToolTip("AutoCompute");
  const menu = Menu.buildFromTemplate([
    {
      label: "Take control now",
      click: () => signalTakeover("panic"),
    },
    {
      label: "Show AutoCompute",
      click: () => {
        mainWindow?.show();
        mainWindow?.focus();
      },
    },
    { type: "separator" },
    { label: "Quit AutoCompute", click: () => app.quit() },
  ]);
  tray.setContextMenu(menu);
}

function registerShortcuts(): void {
  globalShortcut.register("CommandOrControl+Shift+Space", () => signalTakeover("panic"));
  globalShortcut.register("Escape", () => {
    const now = Date.now();
    if (now - lastEscapeAt < 600) {
      signalTakeover("panic");
      lastEscapeAt = 0;
    } else {
      lastEscapeAt = now;
    }
  });
}

app.whenReady().then(() => {
  ipcMain.on("plane:hover", () => signalTakeover("hover"));
  ipcMain.on("plane:click", () => signalTakeover("click"));

  mainWindow = createMainWindow();
  planeWindow = createTakeoverPlane();
  createTray();
  registerShortcuts();

  // The sidecar needs a cloud JWT; in UI-only dev mode it stays unspawned.
  if (process.env.AUTOCOMPUTE_TOKEN || process.env.AUTOCOMPUTE_SIDECAR === "1") {
    spawnSidecar();
  }

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      mainWindow = createMainWindow();
      planeWindow = createTakeoverPlane();
    }
  });
});

app.on("before-quit", () => {
  globalShortcut.unregisterAll();
  try {
    sidecar?.stdin?.end();
    sidecar?.kill();
  } catch {
    /* already gone */
  }
  sidecar = null;
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
