import type { ToolCallBlock, ToolResultBlock } from '@agentscope-ai/agentscope/message';

export const MCP_APP_METADATA_KEY = 'mcp_app';

export type McpAppBinding = {
	mcp_name: string;
	tool_name: string;
	agentscope_name?: string;
	resource_uri: string;
	visibility?: string[];
	tool_call_id?: string;
	arguments?: string;
};

export type McpAppToolPair = {
	call: ToolCallBlock;
	result: ToolResultBlock;
};

export type CallToolResultPayload = {
	content: Array<{ type: string; text?: string; [key: string]: unknown }>;
	structuredContent?: Record<string, unknown>;
	isError?: boolean;
};
