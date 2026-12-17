"""MCP server governance: registry, consent, per-tool policies, revocation.

An MCP server is never trusted by connecting. Registration requires a
named publisher/source + declared tool manifest; every MCP tool gets an
independent policy (default level 2 = capability required, default deny
without a user grant). Revocation instantly invalidates grants and is
checked by the gateway on every call.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

from app.security.control_plane.schema import PermissionLevel


@dataclass
class McpToolPolicy:
    tool_name: str
    description: str = ""
    level: PermissionLevel = PermissionLevel.RESTRICTED
    granted: bool = False  # user consent per tool


@dataclass
class McpServer:
    server_id: str
    name: str
    publisher: str
    source: str
    transport: str = "http"  # http|sse|stdio
    endpoint: str = ""
    tools: dict[str, McpToolPolicy] = field(default_factory=dict)
    consented: bool = False
    revoked: bool = False
    user_id: str = ""
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "server_id": self.server_id, "name": self.name,
            "publisher": self.publisher, "source": self.source,
            "transport": self.transport, "endpoint": self.endpoint,
            "consented": self.consented, "revoked": self.revoked, "user_id": self.user_id,
            "tools": [
                {"tool_name": t.tool_name, "description": t.description,
                 "level": int(t.level), "granted": t.granted}
                for t in self.tools.values()
            ],
            "created_at": self.created_at,
        }



class McpSecurityManager:
    def __init__(self) -> None:
        self._servers: dict[str, McpServer] = {}

    def register(
        self,
        *,
        name: str,
        publisher: str,
        source: str,
        transport: str = "http",
        endpoint: str = "",
        tools: list[dict] | None = None,
        user_id: str = "",
    ) -> McpServer:
        if not name.strip() or not publisher.strip() or not source.strip():
            raise ValueError("mcp server requires name, publisher and source")
        if transport not in {"http", "sse", "stdio"}:
            raise ValueError(f"unsupported transport: {transport}")
        server = McpServer(
            server_id=f"mcp_{uuid.uuid4().hex[:16]}", name=name.strip(),
            publisher=publisher.strip(), source=source.strip(),
            transport=transport, endpoint=endpoint, user_id=user_id,
        )
        for tool in tools or []:
            tool_name = str(tool.get("tool_name") or "").strip()
            if not tool_name:
                continue
            level = PermissionLevel.RESTRICTED
            raw_level = tool.get("level")
            if isinstance(raw_level, int) and 0 <= raw_level <= 4:
                level = PermissionLevel(raw_level)
            server.tools[tool_name] = McpToolPolicy(
                tool_name=tool_name,
                description=str(tool.get("description") or ""),
                level=level, granted=False,
            )
        self._servers[server.server_id] = server
        return server

    def grant_consent(self, server_id: str, *, tool_names: list[str] | None = None) -> McpServer | None:
        server = self._servers.get(server_id)
        if server is None:
            return None
        server.consented = True
        server.revoked = False
        for tool in server.tools.values():
            if tool_names is None or tool.tool_name in tool_names:
                tool.granted = True
        return server

    def revoke(self, server_id: str) -> bool:
        server = self._servers.get(server_id)
        if server is None:
            return False
        server.revoked = True
        server.consented = False
        for tool in server.tools.values():
            tool.granted = False
        return True

    def authorize_tool(self, server_id: str, tool_name: str) -> tuple[bool, str, McpToolPolicy | None]:
        server = self._servers.get(server_id)
        if server is None:
            return False, "unknown_mcp_server", None
        if server.revoked or not server.consented:
            return False, "mcp_not_consented_or_revoked", None
        tool = server.tools.get(tool_name)
        if tool is None:
            return False, "mcp_tool_not_registered", None
        if not tool.granted:
            return False, "mcp_tool_not_granted", tool
        return True, "ok", tool

    def get_server(self, server_id: str) -> McpServer | None:
        return self._servers.get(server_id)

    def list_servers(self, user_id: str | None = None) -> list[McpServer]:
        servers = list(self._servers.values())
        if user_id:
            servers = [s for s in servers if s.user_id in ("", user_id)]
        return servers


mcp_manager = McpSecurityManager()
