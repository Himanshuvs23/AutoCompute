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

  async getApiKeyStatus(): Promise<ApiKeyStatus> {
    const res = await fetch(`${API_BASE}/api/settings/api-key`, { headers: this.headers() });
    if (!res.ok) throw new Error(`BYOK status failed (${res.status})`);
    return (await res.json()) as ApiKeyStatus;
  }

  async saveApiKey(input: ApiKeyInput): Promise<ApiKeyStatus> {
    const res = await fetch(`${API_BASE}/api/settings/api-key`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(input),
    });
    if (!res.ok) throw new Error(`Save API key failed (${res.status})`);
    return (await res.json()) as ApiKeyStatus;
  }

  async deleteApiKey(): Promise<void> {
    const res = await fetch(`${API_BASE}/api/settings/api-key`, {
      method: "DELETE",
      headers: this.headers(),
    });
    if (!res.ok) throw new Error(`Delete API key failed (${res.status})`);
  }

  async testApiKey(): Promise<{ ok: boolean; status: number; models_sample?: string[] }> {
    const res = await fetch(`${API_BASE}/api/settings/api-key/test`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({}),
    });
    if (!res.ok) throw new Error(`Test API key failed (${res.status})`);
    return (await res.json()) as { ok: boolean; status: number; models_sample?: string[] };
  }

  async listDevices(): Promise<DeviceInfo[]> {
    const res = await fetch(`${API_BASE}/api/devices`, { headers: this.headers() });
    if (!res.ok) throw new Error(`List devices failed (${res.status})`);
    const data = (await res.json()) as { devices: DeviceInfo[] };
    return data.devices ?? [];
  }

  async listProviders(): Promise<ProviderPreset[]> {
    const res = await fetch(`${API_BASE}/api/providers`, { headers: this.headers() });
    if (!res.ok) throw new Error(`List providers failed (${res.status})`);
    const data = (await res.json()) as { providers: ProviderPreset[] };
    return data.providers ?? [];
  }

  async getSettings(): Promise<SettingsPayload> {
    const res = await fetch(`${API_BASE}/api/settings`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Get settings failed (${res.status})`);
    return (await res.json()) as SettingsPayload;
  }

  async updateSettings(patch: Partial<UserSettings>): Promise<SettingsPayload> {
    const res = await fetch(`${API_BASE}/api/settings`, {
      method: "PUT",
      headers: this.headers(),
      body: JSON.stringify({ settings: patch }),
    });
    if (!res.ok) throw new Error(`Update settings failed (${res.status})`);
    return (await res.json()) as SettingsPayload;
  }

  async testMcp(server: McpServerDraft): Promise<{ ok: boolean; status?: number; error?: string }> {
    const res = await fetch(`${API_BASE}/api/settings/mcp/test`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(server),
    });
    if (!res.ok) throw new Error(`MCP test failed (${res.status})`);
    return (await res.json()) as { ok: boolean; status?: number; error?: string };
  }

  async listMemoryEntries(includeUnconfirmed = true): Promise<MemoryEntry[]> {
    const res = await fetch(
      `${API_BASE}/api/memory/entries?include_unconfirmed=${includeUnconfirmed}`,
      { headers: this.headers() },
    );
    if (!res.ok) throw new Error(`List memory failed (${res.status})`);
    const data = (await res.json()) as { entries: MemoryEntry[] };
    return data.entries ?? [];
  }

  async createMemoryEntry(input: {
    namespace: string;
    key: string;
    value: string;
    confidence?: number;
  }): Promise<MemoryEntry> {
    const res = await fetch(`${API_BASE}/api/memory/entries`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify(input),
    });
    if (!res.ok) throw new Error(`Add memory failed (${res.status})`);
    return (await res.json()) as MemoryEntry;
  }

  async confirmMemoryEntry(entryId: string): Promise<MemoryEntry> {
    const res = await fetch(`${API_BASE}/api/memory/entries/${entryId}/confirm`, {
      method: "POST",
      headers: this.headers(),
      body: JSON.stringify({}),
    });
    if (!res.ok) throw new Error(`Confirm memory failed (${res.status})`);
    return (await res.json()) as MemoryEntry;
  }

  async deleteMemoryEntry(entryId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/api/memory/entries/${entryId}`, {
      method: "DELETE",
      headers: this.headers(),
    });
    if (!res.ok) throw new Error(`Delete memory failed (${res.status})`);
  }

  async cpStatus(): Promise<CpStatus> {
    const res = await fetch(`${API_BASE}/control-plane/status`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Control-plane status failed (${res.status})`);
    return (await res.json()) as CpStatus;
  }

  async cpTrip(reason: string): Promise<void> {
    const res = await fetch(`${API_BASE}/control-plane/kill-switch`, {
      method: "POST", headers: this.headers(), body: JSON.stringify({ reason }),
    });
    if (!res.ok) throw new Error(`Kill switch failed (${res.status})`);
  }

  async cpReset(): Promise<void> {
    const res = await fetch(`${API_BASE}/control-plane/kill-switch/reset`, {
      method: "POST", headers: this.headers(), body: JSON.stringify({}),
    });
    if (!res.ok) throw new Error(`Kill-switch reset failed (${res.status})`);
  }

  async cpPolicies(): Promise<CpPolicies> {
    const res = await fetch(`${API_BASE}/control-plane/policies`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Policies failed (${res.status})`);
    return (await res.json()) as CpPolicies;
  }

  async cpCapabilities(): Promise<CpCapability[]> {
    const res = await fetch(`${API_BASE}/control-plane/capabilities`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Capabilities failed (${res.status})`);
    return ((await res.json()) as { capabilities: CpCapability[] }).capabilities ?? [];
  }

  async cpIssueCapability(input: { tool_name: string; resource_scope: string; max_executions: number }): Promise<string> {
    const res = await fetch(`${API_BASE}/control-plane/capabilities`, {
      method: "POST", headers: this.headers(), body: JSON.stringify(input),
    });
    if (!res.ok) throw new Error(`Issue capability failed (${res.status})`);
    return ((await res.json()) as { capability_token: string }).capability_token;
  }

  async cpRevokeCapability(capabilityId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/control-plane/capabilities/${capabilityId}`, {
      method: "DELETE", headers: this.headers(),
    });
    if (!res.ok) throw new Error(`Revoke capability failed (${res.status})`);
  }

  async cpApprovals(): Promise<CpApproval[]> {
    const res = await fetch(`${API_BASE}/control-plane/approvals`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Approvals failed (${res.status})`);
    return ((await res.json()) as { approvals: CpApproval[] }).approvals ?? [];
  }

  async cpApprove(approvalId: string): Promise<string> {
    const res = await fetch(`${API_BASE}/control-plane/approvals/${approvalId}/approve`, {
      method: "POST", headers: this.headers(), body: JSON.stringify({}),
    });
    if (!res.ok) throw new Error(`Approve failed (${res.status})`);
    return ((await res.json()) as { approval_token: string }).approval_token;
  }

  async cpDeny(approvalId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/control-plane/approvals/${approvalId}/deny`, {
      method: "POST", headers: this.headers(), body: JSON.stringify({}),
    });
    if (!res.ok) throw new Error(`Deny failed (${res.status})`);
  }

  async cpAudit(): Promise<{ events: CpAuditEvent[]; chain_valid: boolean; suspicious_denials: number }> {
    const res = await fetch(`${API_BASE}/control-plane/audit?limit=30`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Audit failed (${res.status})`);
    return (await res.json()) as { events: CpAuditEvent[]; chain_valid: boolean; suspicious_denials: number };
  }

  async cpMcpServers(): Promise<CpMcpServer[]> {
    const res = await fetch(`${API_BASE}/control-plane/mcp`, { headers: this.headers() });
    if (!res.ok) throw new Error(`MCP list failed (${res.status})`);
    return ((await res.json()) as { servers: CpMcpServer[] }).servers ?? [];
  }

  async cpMcpConsent(serverId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/control-plane/mcp/servers/${serverId}/consent`, {
      method: "POST", headers: this.headers(), body: JSON.stringify({}),
    });
    if (!res.ok) throw new Error(`MCP consent failed (${res.status})`);
  }

  async cpMcpRevoke(serverId: string): Promise<void> {
    const res = await fetch(`${API_BASE}/control-plane/mcp/servers/${serverId}/revoke`, {
      method: "POST", headers: this.headers(), body: JSON.stringify({}),
    });
    if (!res.ok) throw new Error(`MCP revoke failed (${res.status})`);
  }

  async getTaskChat(taskId: string): Promise<TaskChat> {
    const res = await fetch(`${API_BASE}/api/tasks/${taskId}/chat`, { headers: this.headers() });
    if (!res.ok) throw new Error(`Load chat failed (${res.status})`);
    return (await res.json()) as TaskChat;
  }
}

export { API_BASE };


export interface ApiKeyStatus {
  configured: boolean;
  provider: string | null;
  key_masked: string | null;
  planner_model: string | null;
  vision_model: string | null;
  verifier_model: string | null;
}

export interface DeviceInfo {
  device_id: string;
  user_id: string;
  connected_at: number | null;
}

export interface ApiKeyInput {
  provider: string;
  api_key: string;
  planner_model?: string | null;
  vision_model?: string | null;
  verifier_model?: string | null;
  base_url?: string | null;
}


export interface ProviderPreset {
  id: string;
  label: string;
  base_url: string;
  default_planner: string;
  default_vision: string;
  key_hint: string;
  docs_url: string;
  local: boolean;
  requires_custom_base_url: boolean;
}

export interface McpServerDraft {
  name: string;
  transport: string;
  command?: string | null;
  url?: string | null;
  enabled: boolean;
}

export interface UserSettings {
  skills: Record<string, boolean>;
  plugins: Record<string, boolean>;
  voice: {
    min_hold_ms: number;
    auto_start_task: boolean;
    tts_enabled: boolean;
    stt_backend: string;
    dictation_paste: boolean;
  };
  mcp_servers: McpServerDraft[];
  advanced: { agent_max_steps: number; workspace_root: string };
  safety: {
    block_sensitive_apps: boolean;
    trash_only_delete: boolean;
    confirm_financial_operations: boolean;
    confirm_external_sends: boolean;
    allow_app_installs: boolean;
    allow_permanent_delete: boolean;
    allow_elevated_terminal: boolean;
    allow_sensitive_app_control: boolean;
  };
}

export interface SettingsPayload {
  settings: UserSettings;
  skill_catalog: Array<{ id: string; label: string; description: string }>;
  plugin_catalog: Array<{ id: string; label: string; version: string; permissions: string[] }>;
}


export interface MemoryEntry {
  entry_id: string;
  user_id: string;
  namespace: string;
  key: string;
  value: string;
  confidence: number;
  source: string;
  confirmed: boolean;
  created_at: number;
  updated_at: number;
}


export interface CpStatus {
  policy_version: string;
  kill_switch: { active: boolean; reason: string; scope: string; tripped_at: number | null };
  pending_approvals: number;
  active_capabilities: number;
  audit_chain_valid: boolean;
  audit_events: number;
}

export interface CpCapability {
  capability_id: string;
  tool_name: string;
  resource_scope: string;
  max_executions: number;
  executions_used: number;
  expires_at: number;
  revoked: boolean;
  risk: string;
}

export interface CpApproval {
  approval_id: string;
  tool_name: string;
  operation: string;
  target_resource: string;
  destination: string;
  risk: string;
  reason: string;
  status: string;
  expires_at: number;
}

export interface CpAuditEvent {
  event_id: string;
  timestamp: number;
  tool_id: string;
  operation: string;
  risk: string;
  decision: string;
  failure_reason: string;
}

export interface CpMcpServer {
  server_id: string;
  name: string;
  publisher: string;
  transport: string;
  consented: boolean;
  revoked: boolean;
  tools: Array<{ tool_name: string; granted: boolean; level: number }>;
}

export interface CpPolicies {
  policy_version: string;
  tools: Array<{ tool_name: string; level: number; category: string }>;
  agent_roles: Array<{ role: string; description: string; can_execute: boolean; max_level: number }>;
}


export interface ChatMessage {
  role: "human" | "ai";
  kind: string;
  text: string;
  status?: string;
}

export interface TaskChat {
  task_id: string;
  goal: string;
  status: string;
  control_state: string;
  messages: ChatMessage[];
}
