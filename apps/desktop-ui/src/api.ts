/** Typed client for the AutoCompute FastAPI gateway. */

export interface TaskRecord {
  task_id: string;
  goal: string;
  status: string;
  control_state: string;
  step_index: number;
  final_summary: string | null;
  error: string | null;
  events: Array<Record<string, unknown>>;
}

const API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") ??
  "http://127.0.0.1:8000";

export class ApiClient {
  private token: string | null = null;

  constructor() {
    this.token = localStorage.getItem("autocompute_token");
  }

  get authenticated(): boolean {
    return this.token !== null;
  }

  async login(email: string, password: string, deviceId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/api/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, device_id: deviceId }),
    });
    if (!res.ok) throw new Error(`Login failed (${res.status})`);
    const data = (await res.json()) as { access_token: string };
    this.token = data.access_token;
    localStorage.setItem("autocompute_token", data.access_token);
  }

  logout(): void {
    this.token = null;
    localStorage.removeItem("autocompute_token");
  }

  private headers(): Record<string, string> {
    return {
      "Content-Type": "application/json",
      ...(this.token ? { Authorization: `Bearer ${this.token}` } : {}),
    };
  }

  async createTask(goal: string, deviceId: string): Promise<TaskRecord> {
    const res = await fetch(`${API_BASE}/api/tasks`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ goal, device_id: deviceId }),
    });
    if (!res.ok) throw new Error(`Create task failed (${res.status})`);
    return (await res.json()) as TaskRecord;
  }

  async listTasks(): Promise<TaskRecord[]> {
    const res = await fetch(`${API_BASE}/api/tasks`, { headers: this.headers() });
    if (!res.ok) throw new Error(`List tasks failed (${res.status})`);
    return (await res.json()) as TaskRecord[];
  }

  async getTask(taskId: string): Promise<TaskRecord> {
    const res = await fetch(`${API_BASE}/api/tasks/${taskId}`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Get task failed (${res.status})`);
    return (await res.json()) as TaskRecord;
  }

  async resume(taskId: string, approved: boolean): Promise<void> {
    const res = await fetch(`${API_BASE}/api/tasks/${taskId}/resume`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ approved }),
    });
    if (!res.ok) throw new Error(`Resume failed (${res.status})`);
  }

  async takeover(taskId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/api/tasks/${taskId}/takeover`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({}),
    });
    if (!res.ok) throw new Error(`Takeover failed (${res.status})`);
  }

  async voice(taskId: string, transcript: string): Promise<void> {
    const res = await fetch(`${API_BASE}/api/tasks/${taskId}/voice`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({ transcript }),
    });
    if (!res.ok) throw new Error(`Voice failed (${res.status})`);
  }
}

export { API_BASE };
