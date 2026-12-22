import type { Msg } from '@agentscope-ai/agentscope/message';

import { collectSuccessfulMcpToolPairs } from './collect';
import { McpAppCard } from './McpAppCard';

type McpAppHostProps = {
	message: Msg;
	agentId: string | null;
	sessionId: string | null;
};

export function McpAppHost({ message, agentId, sessionId }: McpAppHostProps) {
	if (!agentId || !sessionId) return null;
	const pairs = collectSuccessfulMcpToolPairs(message);
	if (pairs.length === 0) return null;
	return (
		<div className="flex flex-col gap-2">
			{pairs.map((pair) => (
				<McpAppCard
					key={pair.call.id}
					agentId={agentId}
					sessionId={sessionId}
					pair={pair}
				/>
			))}
		</div>
	);
}
