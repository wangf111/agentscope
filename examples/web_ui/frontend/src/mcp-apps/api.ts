import { client } from '@/api/client';

import type { CallToolResultPayload, McpAppBinding } from './types';

export async function resolveMcpApp(params: {
	agentId: string;
	sessionId: string;
	toolName: string;
}): Promise<McpAppBinding | null> {
	const response = await client.post<{ app: McpAppBinding | null }>(
		'/mcp-apps/resolve',
		{
			agent_id: params.agentId,
			session_id: params.sessionId,
			tool_name: params.toolName,
		},
		undefined,
		{ silent: true },
	);
	return response.app;
}

export async function createMcpAppViewToken(params: {
	agentId: string;
	sessionId: string;
	mcpName: string;
	resourceUri: string;
}): Promise<{ token: string; expires_at: number }> {
	return client.post('/mcp-apps/view-token', {
		agent_id: params.agentId,
		session_id: params.sessionId,
		mcp_name: params.mcpName,
		resource_uri: params.resourceUri,
	});
}

export async function callMcpAppTool(params: {
	agentId: string;
	sessionId: string;
	mcpName: string;
	name: string;
	arguments?: Record<string, unknown>;
}): Promise<CallToolResultPayload> {
	return client.post(
		'/mcp-apps/tools/call',
		{
			agent_id: params.agentId,
			session_id: params.sessionId,
			mcp_name: params.mcpName,
			name: params.name,
			arguments: params.arguments ?? {},
		},
		undefined,
		{ silent: true },
	);
}
