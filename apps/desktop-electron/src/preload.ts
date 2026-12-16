import { contextBridge, ipcRenderer } from "electron";

contextBridge.exposeInMainWorld("autocompute", {
  platform: process.platform,
  /** Notify the main process that the cursor entered the Takeover Plane. */
  hoverTakeoverPlane: () => ipcRenderer.send("plane:hover"),
  /** Notify the main process that the plane pill was clicked. */
  clickTakeoverPlane: () => ipcRenderer.send("plane:click"),
  /** Subscribe to hardware takeover events ("hover" | "panic" | "voice"). */
  onTakeover: (callback: (reason: string) => void) => {
    const handler = (_event: Electron.IpcRendererEvent, reason: string) => callback(reason);
    ipcRenderer.on("autocompute:takeover", handler);
    return () => ipcRenderer.removeListener("autocompute:takeover", handler);
  },
});
