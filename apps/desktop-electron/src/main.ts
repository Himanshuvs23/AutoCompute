/**
 * AutoCompute Electron main process.
 *
 * Responsibilities:
 * - Main app window (React UI) + transparent always-on-top Takeover Plane.
 * - Spawn/supervise the Python GUI controller (apps/local-controller/python).
 * - Hardware takeover signals: plane hover (renderer IPC), plane click,
 *   global panic hotkey (Cmd/Ctrl+Shift+Space) and Esc double-tap. All of
 *   them write a JSON line to the sidecar's stdin, which trips the daemon's
 *   local takeover lock immediately — before any cloud round-trip.
 */

import { spawn, type ChildProcess } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

import {
  BrowserWindow,
  dialog,
  Menu,
  Tray,
  app,
  globalShortcut,
  ipcMain,
  nativeImage,
  safeStorage,
  screen,
  shell,
} from "electron";

let mainWindow: BrowserWindow | null = null;
let planeWindow: BrowserWindow | null = null;
let cursorWindow: BrowserWindow | null = null;
let voicePillWindow: BrowserWindow | null = null;
let voicePillHideTimer: ReturnType<typeof setTimeout> | null = null;
const pillStateFile = () => path.join(app.getPath("userData"), "pill-position.json");

function loadPillPosition(): { x: number; y: number } | null {
  try {
    const raw = readFileSync(pillStateFile(), "utf-8");
    const parsed = JSON.parse(raw) as { x?: number; y?: number };
    if (typeof parsed.x === "number" && typeof parsed.y === "number") return { x: parsed.x, y: parsed.y };
  } catch { /* first run */ }
  return null;
}

function savePillPosition(x: number, y: number): void {
  try {
    writeFileSync(pillStateFile(), JSON.stringify({ x, y }));
  } catch { /* best effort */ }
}

function forwardTalkKey(ctrl: boolean, spaceDown: boolean): void {
  try {
    sidecar?.stdin?.write(`${JSON.stringify({ type: "talk_key", ctrl, space_down: spaceDown })}\n`);
  } catch { /* sidecar absent in UI-only dev mode */ }
}
let quitting = false;
let taskActive = false;
let lastTaskPayload: Record<string, unknown> | null = null;

function setTaskActive(active: boolean, payload: Record<string, unknown> | null = null): void {
  taskActive = active;
  lastTaskPayload = payload;
  for (const win of [planeWindow, cursorWindow, voicePillWindow]) {
    if (!win || win.isDestroyed()) continue;
    // Overlays are only visible while a task is actually assigned/running.
    if (win === voicePillWindow) {
      if (active) win.showInactive(); else win.hide();
    } else if (active) {
      win.showInactive();
    } else {
      win.hide();
    }
    if (payload) win.webContents.send("autocompute:task", payload);
  }
}

function lockZoom(win: BrowserWindow): void {
  win.webContents.on("did-finish-load", () => {
    win.webContents.setZoomFactor(1);
    win.webContents.setVisualZoomLevelLimits(1, 1);
  });
  win.webContents.on("zoom-changed", () => {
    win.webContents.setZoomFactor(1);
  });
}
let sidecarRestarts = 0;
let sidecarRespawnTimer: ReturnType<typeof setTimeout> | null = null;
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

function resolveNativeHelper(): string | null {
  const configured = process.env.AUTOCOMPUTE_SWIFT_HELPER;
  if (configured && existsSync(configured)) return configured;
  const candidates = [
    path.join(repoRoot(), "apps", "local-controller", "swift", ".build", "release", "AutoComputeHelper"),
    path.join(repoRoot(), "apps", "local-controller", "swift", ".build", "debug", "AutoComputeHelper"),
    path.join(__dirname, "../native/AutoComputeHelper"),
    path.join(process.resourcesPath ?? "", "native", "AutoComputeHelper"),
  ];
  return candidates.find((candidate) => candidate && existsSync(candidate)) ?? null;
}

function readCachedByokKey(): string | null {
  try {
    const cacheFile = path.join(app.getPath("userData"), "byok.local.enc");
    if (!existsSync(cacheFile)) return null;
    if (!safeStorage.isEncryptionAvailable()) return null;
    const decrypted = safeStorage.decryptString(readFileSync(cacheFile));
    return decrypted && decrypted.length > 0 ? decrypted : null;
  } catch {
    return null;
  }
}

function spawnSidecar(): void {
  if (sidecar) return;
  const python = resolveSidecarPython();
  const controllerPath = path.join(repoRoot(), "apps", "local-controller", "python");
  const protocolPath = path.join(repoRoot(), "packages", "protocol", "python");
  const helperPath = resolveNativeHelper();
  const cachedKey = readCachedByokKey();
  const env: NodeJS.ProcessEnv = {
    ...process.env,
    ...(helperPath ? { AUTOCOMPUTE_SWIFT_HELPER: helperPath } : {}),
    ...(cachedKey && !process.env.AUTOCOMPUTE_BYOK_API_KEY ? { AUTOCOMPUTE_BYOK_API_KEY: cachedKey } : {}),
    PYTHONPATH: `${controllerPath}:${protocolPath}${process.env.PYTHONPATH ? `:${process.env.PYTHONPATH}` : ""}`,
    AUTOCOMPUTE_WORKSPACE: process.env.AUTOCOMPUTE_WORKSPACE ?? path.join(app.getPath("home"), "AIWorkspace"),
  };
  const goalFile = path.join(app.getPath("userData"), "current-goal.txt");
  sidecar = spawn(python, ["-m", "autocompute_controller.main", "run", "--goal-file", goalFile, "--decider", "heuristic", "--voice"], {
    cwd: repoRoot(),
    env,
    stdio: ["pipe", "pipe", "inherit"],
  });

  // Daemon stdout is a JSON-lines channel (cursor/voice events for the
  // visible agent cursor + dictation UI). Logs go to stderr (inherited).
  let buffer = "";
  sidecar.stdout?.on("data", (chunk: Buffer) => {
    buffer += chunk.toString();
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      const trimmed = line.trim();
      if (!trimmed) continue;
      try {
        const event = JSON.parse(trimmed) as Record<string, unknown>;
        sidecarRestarts = 0; // healthy sign of life
        if (event.type === "cursor_event") {
          if (!taskActive) setTaskActive(true, { status: "running", goal: String(event.label ?? "") });
          const payload = { x: Number(event.x ?? 0), y: Number(event.y ?? 0),
                            label: String(event.label ?? "AI"), state: String(event.state ?? "acting") };
          mainWindow?.webContents.send("autocompute:cursor", payload);
          cursorWindow?.webContents.send("autocompute:cursor", payload);
          planeWindow?.webContents.send("autocompute:cursor", payload);
        } else if (event.type === "voice_state" || event.type === "voice_partial" || event.type === "voice_final") {
          mainWindow?.webContents.send("autocompute:voice", event);
          voicePillWindow?.webContents.send("autocompute:voice", event);
          planeWindow?.webContents.send("autocompute:voice", event);
          if (event.type === "voice_state") {
            const state = event as { recording?: boolean; pending?: boolean };
            if (state.recording || state.pending) {
              if (voicePillHideTimer) clearTimeout(voicePillHideTimer);
              voicePillWindow?.showInactive();  // dictation pill shows for voice alone
            } else if (!taskActive) {
              if (voicePillHideTimer) clearTimeout(voicePillHideTimer);
              voicePillHideTimer = setTimeout(() => voicePillWindow?.hide(), 1800);
            }
          } else if (event.type === "voice_final") {
            const text = String(event.transcript ?? "").trim();
            if (text) setTaskActive(true, { status: "running", goal: text });
            else if (voicePillHideTimer) clearTimeout(voicePillHideTimer);
            if (!taskActive && text === "") {
              voicePillHideTimer = setTimeout(() => voicePillWindow?.hide(), 1800);
            }
          }
        }
      } catch {
        process.stderr.write(`[autocompute-daemon] ${trimmed}\n`);
      }
    }
  });

  sidecar.on("exit", (code) => {
    process.stderr.write(`[autocompute] python sidecar exited (${code})\n`);
    sidecar = null;
    setTaskActive(false, { status: "completed" });
    const pendingGoal = (() => {
      try {
        return readFileSync(path.join(app.getPath("userData"), "current-goal.txt"), "utf-8").trim().length > 0;
      } catch { return false; }
    })();
    if (!quitting && pendingGoal && process.env.AUTOCOMPUTE_NO_SIDECAR !== "1" && sidecarRestarts < 3) {
      sidecarRestarts += 1;
      sidecarRespawnTimer = setTimeout(() => spawnSidecar(), 2000);
    }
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
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      zoomFactor: 1,
    },
  });
  lockZoom(win);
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

function themeForHour(hour: number): string {
  if (hour < 12) return "morning";
  if (hour < 17) return "afternoon";
  if (hour < 21) return "evening";
  return "night";
}

function pushPillTheme(): void {
  const theme = themeForHour(new Date().getHours());
  voicePillWindow?.webContents.send("autocompute:theme", theme);
  planeWindow?.webContents.send("autocompute:theme", theme);
}

function createVoicePillWindow(): BrowserWindow {
  const { width, height } = screen.getPrimaryDisplay().workAreaSize;
  const pillWidth = 430;
  const saved = loadPillPosition();
  const win = new BrowserWindow({
    width: pillWidth,
    height: 64,
    x: saved?.x ?? Math.round((width - pillWidth) / 2),
    y: saved?.y ?? Math.max(0, height - 84),
    frame: false,
    transparent: true,
    hasShadow: false,
    focusable: false,
    skipTaskbar: true,
    fullscreenable: false,
    resizable: false,
    movable: true,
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
  // Visible in every Space and over other apps — dictation works while the
  // main window is minimized or buried. Draggable via -webkit-app-region.
  win.setVisibleOnAllWorkspaces(true);
  void win.loadFile(path.join(__dirname, "../src/voice-pill.html"));
  win.on("moved", () => {
    const [x, y] = win.getPosition();
    savePillPosition(x, y);
  });
  win.on("closed", () => {
    voicePillWindow = null;
  });
  return win;
}

function createCursorWindow(): BrowserWindow {
  const { width, height } = screen.getPrimaryDisplay().workAreaSize;
  const win = new BrowserWindow({
    width,
    height,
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
    show: false,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      zoomFactor: 1,
    },
  });
  lockZoom(win);
  win.setAlwaysOnTop(true, "screen-saver");
  win.setIgnoreMouseEvents(true, { forward: true });
  void win.loadFile(path.join(__dirname, "../src/cursor.html"));
  win.on("closed", () => {
    cursorWindow = null;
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
  ipcMain.on("pill:stop", () => signalTakeover("panic"));
  ipcMain.on("pill:resize", (_event, expanded: boolean) => {
    if (!voicePillWindow) return;
    const [x, y] = voicePillWindow.getPosition();
    voicePillWindow.setBounds({ x, y, width: 430, height: expanded ? 230 : 64 });
  });
  ipcMain.on("pill:submit-task", (_event, goal: string) => {
    const text = String(goal ?? "").trim();
    if (!text) return;
    writeFileSync(path.join(app.getPath("userData"), "current-goal.txt"), text);
    setTaskActive(true, { status: "running", goal: text });
    if (!sidecar) spawnSidecar();
    mainWindow?.webContents.send("autocompute:voice", { type: "voice_final", transcript: text });
  });
  ipcMain.on("pill:resume", () => {
    try {
      sidecar?.stdin?.write(`${JSON.stringify({ type: "resume_agent" })}\n`);
    } catch { /* sidecar absent in UI-only dev mode */ }
    mainWindow?.webContents.send("autocompute:resumed", "");
    planeWindow?.webContents.send("autocompute:resumed", "");
    voicePillWindow?.webContents.send("autocompute:resumed", "");
  });
  ipcMain.on("pill:mic-hold", (_event, held: boolean) => {
    forwardTalkKey(true, Boolean(held));
  });
  ipcMain.on("pill:text-input", async () => {
    const result = await dialog.showMessageBox(mainWindow!, {
      type: "question",
      title: "AutoCompute task",
      message: "Type a task goal, or hold Ctrl+Space and speak instead.",
      buttons: ["Cancel"],
    });
    void result;
    mainWindow?.show();
    mainWindow?.focus();
    mainWindow?.webContents.send("autocompute:focus-goal", "");
  });
  ipcMain.on("plane:click", () => signalTakeover("click"));

  mainWindow = createMainWindow();
  planeWindow = createTakeoverPlane();
  cursorWindow = createCursorWindow();
  voicePillWindow = createVoicePillWindow();

  // BYOK device cache: encrypt with safeStorage (Keychain-backed on macOS)
  // and persist only ciphertext in userData.
  ipcMain.handle("byok:store-local", (_event, apiKey: string) => {
    try {
      if (!safeStorage.isEncryptionAvailable()) return false;
      const encrypted = safeStorage.encryptString(String(apiKey ?? ""));
      writeFileSync(path.join(app.getPath("userData"), "byok.local.enc"), encrypted);
      return true;
    } catch {
      return false;
    }
  });
  ipcMain.handle("byok:read-local", () => readCachedByokKey());
  ipcMain.handle("gui:run-goal", (_event, goal: string) => {
    const text = String(goal ?? "").trim();
    if (!text) return { ok: false, error: "goal_required" };
    writeFileSync(path.join(app.getPath("userData"), "current-goal.txt"), text);
    setTaskActive(true, { status: "running", goal: text });
    if (!sidecar) spawnSidecar();
    return { ok: true };
  });
  ipcMain.on("permissions:open", (_event, kind: string) => {
    const panes: Record<string, string> = {
      screen: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
      accessibility: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
      microphone: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone",
      speech: "x-apple.systempreferences:com.apple.preference.security?Privacy_SpeechRecognition",
    };
    void shell.openExternal(panes[kind] ?? panes.screen);
  });
  createTray();
  registerShortcuts();
  pushPillTheme();
  setInterval(pushPillTheme, 60_000);

  // NO auto-start: the agent must never act without an explicit goal
  // from the user. Clear any stale goal file from previous sessions so
  // nothing can replay. The controller spawns only on task submission.
  try {
    const stale = path.join(app.getPath("userData"), "current-goal.txt");
    if (existsSync(stale)) writeFileSync(stale, "");
  } catch { /* best effort */ }
  if (process.env.AUTOCOMPUTE_NO_SIDECAR === "1") {
    process.stderr.write("[autocompute] sidecar spawn disabled (AUTOCOMPUTE_NO_SIDECAR=1)\n");
  }

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      mainWindow = createMainWindow();
      planeWindow = createTakeoverPlane();
      cursorWindow = createCursorWindow();
      voicePillWindow = createVoicePillWindow();
    }
  });
});

app.on("before-quit", () => {
  quitting = true;
  if (sidecarRespawnTimer) clearTimeout(sidecarRespawnTimer);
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
