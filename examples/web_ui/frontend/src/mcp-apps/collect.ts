import type { Msg, ToolCallBlock, ToolResultBlock } from '@agentscope-ai/agentscope/message';

import { MCP_APP_METADATA_KEY, type McpAppBinding, type McpAppToolPair } from './types';

function isRecord(value: unknown): value is Record<string, unknown> {
	return typeof value === 'object' && value !== null;
}

export function readBindingFromMetadata(
	result: ToolResultBlock | undefined,
): McpAppBinding | null {
	const raw = result?.metadata?.[MCP_APP_METADATA_KEY];
	if (!isRecord(raw)) return null;
	if (typeof raw.mcp_name !== 'string' || typeof raw.resource_uri !== 'string') {
		return null;
	}
	return {
		mcp_name: raw.mcp_name,
		tool_name: typeof raw.tool_name === 'string' ? raw.tool_name : '',
		resource_uri: raw.resource_uri,
		tool_call_id: typeof raw.tool_call_id === 'string' ? raw.tool_call_id : undefined,
		arguments: typeof raw.arguments === 'string' ? raw.arguments : undefined,
	};
}

export function collectSuccessfulMcpToolPairs(message: Msg): McpAppToolPair[] {
	if (message.role !== 'assistant' || !Array.isArray(message.content)) return [];
	const calls = new Map<string, ToolCallBlock>();
	const pairs: McpAppToolPair[] = [];
	for (const block of message.content) {
		if (block.type === 'tool_call') calls.set(block.id, block);
		if (block.type !== 'tool_result' || block.state !== 'success') continue;
		const call = calls.get(block.id);
		if (!call || !call.name.startsWith('mcp__')) continue;
		pairs.push({ call, result: block });
	}
	return pairs;
}

export function parseToolArguments(input: string | undefined): Record<string, unknown> {
	if (!input) return {};
	try {
		const parsed = JSON.parse(input) as unknown;
		return isRecord(parsed) ? parsed : {};
	} catch {
		return {};
	}
}

export function toolResultToCallToolResult(result: ToolResultBlock): {
	content: Array<{ type: 'text'; text: string }>;
	structuredContent?: Record<string, unknown>;
	isError?: boolean;
} {
	const text =
		typeof result.output === 'string'
			? result.output
			: result.output
					.map((block) => (block.type === 'text' ? block.text : ''))
					.filter(Boolean)
					.join('\n');
	let structuredContent: Record<string, unknown> | undefined;
	try {
		const parsed = JSON.parse(text) as unknown;
		if (isRecord(parsed)) structuredContent = parsed;
	} catch {
		structuredContent = undefined;
	}
	return {
		content: [{ type: 'text', text }],
		structuredContent,
		isError: result.state === 'error',
	};
}
