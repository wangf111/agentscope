import { AppBridge, PostMessageTransport } from '@modelcontextprotocol/ext-apps/app-bridge';
import { useEffect, useRef, useState } from 'react';

import { getBaseUrl } from '@/api/client';
import { useTranslation } from '@/i18n/useI18n';

import { callMcpAppTool, createMcpAppViewToken, resolveMcpApp } from './api';
import {
	parseToolArguments,
	readBindingFromMetadata,
	toolResultToCallToolResult,
} from './collect';
import type { McpAppBinding, McpAppToolPair } from './types';

type McpAppCardProps = {
	agentId: string;
	sessionId: string;
	pair: McpAppToolPair;
};

export function McpAppCard({ agentId, sessionId, pair }: McpAppCardProps) {
	const { t } = useTranslation();
	const iframeRef = useRef<HTMLIFrameElement>(null);
	const [binding, setBinding] = useState<McpAppBinding | null>(
		readBindingFromMetadata(pair.result),
	);
	const [viewUrl, setViewUrl] = useState<string | null>(null);
	const [height, setHeight] = useState(640);
	const [error, setError] = useState<string | null>(null);
	const [resolved, setResolved] = useState(Boolean(readBindingFromMetadata(pair.result)));

	useEffect(() => {
		let cancelled = false;
		const existing = readBindingFromMetadata(pair.result);
		if (existing) {
			setBinding(existing);
			setResolved(true);
			return;
		}
		resolveMcpApp({
			agentId,
			sessionId,
			toolName: pair.call.name,
		})
			.then((app) => {
				if (cancelled) return;
				setBinding(app);
				setResolved(true);
			})
			.catch((err: unknown) => {
				if (cancelled) return;
				setResolved(true);
				setError(err instanceof Error ? err.message : String(err));
			});
		return () => {
			cancelled = true;
		};
	}, [agentId, sessionId, pair.call.name, pair.result]);

	useEffect(() => {
		if (!binding) return;
		let cancelled = false;
		createMcpAppViewToken({
			agentId,
			sessionId,
			mcpName: binding.mcp_name,
			resourceUri: binding.resource_uri,
		})
			.then(({ token }) => {
				if (cancelled) return;
				const url = new URL('/mcp-apps/view', getBaseUrl());
				url.searchParams.set('token', token);
				setViewUrl(url.toString());
			})
			.catch((err: unknown) => {
				if (cancelled) return;
				setError(err instanceof Error ? err.message : String(err));
			});
		return () => {
			cancelled = true;
		};
	}, [agentId, sessionId, binding]);

	useEffect(() => {
		const iframe = iframeRef.current;
		if (!iframe || !viewUrl || !binding) return;
		let disposed = false;
		let bridge: AppBridge | null = null;

		const connect = async () => {
			if (!iframe.contentWindow || disposed) return;
			bridge = new AppBridge(
				null,
				{ name: 'AgentScope', version: '2.0.0' },
				{
					serverTools: {},
					logging: {},
					openLinks: {},
					message: { text: {} },
					updateModelContext: { text: {} },
				},
				{
					hostContext: {
						theme: document.documentElement.classList.contains('dark')
							? 'dark'
							: 'light',
						displayMode: 'inline',
						locale: navigator.language,
						platform: 'web',
					},
				},
			);
			bridge.onsizechange = ({ height: nextHeight }) => {
				if (typeof nextHeight === 'number' && nextHeight > 0) {
					setHeight(Math.min(Math.max(nextHeight, 320), 2400));
				}
			};
			bridge.oncalltool = async (params) => {
				const result = await callMcpAppTool({
					agentId,
					sessionId,
					mcpName: binding.mcp_name,
					name: params.name,
					arguments: (params.arguments ?? {}) as Record<string, unknown>,
				});
				return result as Awaited<ReturnType<NonNullable<AppBridge['oncalltool']>>>;
			};
			bridge.onopenlink = async ({ url }) => {
				window.open(url, '_blank', 'noopener,noreferrer');
				return {};
			};
			bridge.onmessage = async () => ({});
			bridge.onupdatemodelcontext = async () => ({});
			bridge.oninitialized = () => {
				void bridge?.sendToolInput({
					arguments: parseToolArguments(pair.call.input),
				});
				void bridge?.sendToolResult(toolResultToCallToolResult(pair.result));
			};
			const transport = new PostMessageTransport(
				iframe.contentWindow,
				iframe.contentWindow,
			);
			await bridge.connect(transport);
		};

		const onLoad = () => {
			void connect().catch((err: unknown) => {
				if (!disposed) {
					setError(err instanceof Error ? err.message : String(err));
				}
			});
		};
		iframe.addEventListener('load', onLoad);
		if (iframe.contentDocument?.readyState === 'complete') onLoad();
		return () => {
			disposed = true;
			iframe.removeEventListener('load', onLoad);
			void bridge?.teardownResource({}).catch(() => undefined);
		};
	}, [agentId, sessionId, binding, viewUrl, pair.call.input, pair.result]);

	if (!resolved) return null;
	if (!binding) return null;

	return (
		<div className="mt-2 overflow-hidden rounded-lg border bg-background">
			<div className="border-b px-3 py-2 text-xs text-muted-foreground">
				{t('mcpApp.title')}
			</div>
			{error ? (
				<div className="px-3 py-2 text-sm text-destructive">{error}</div>
			) : viewUrl ? (
				<iframe
					ref={iframeRef}
					title={t('mcpApp.title')}
					src={viewUrl}
					sandbox="allow-scripts allow-same-origin allow-forms allow-popups"
					className="w-full border-0 bg-white"
					style={{ height }}
				/>
			) : (
				<div className="px-3 py-6 text-sm text-muted-foreground">{t('mcpApp.loading')}</div>
			)}
		</div>
	);
}
