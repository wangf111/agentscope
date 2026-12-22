export type ReplyProgressPhase = 'preparing' | 'thinking' | 'tool' | 'writing';

export interface ProgressBlock {
	type: string;
	id?: string;
	finished_at?: string | null;
	state?: string;
}

export interface ProgressMessage {
	role: string;
	finished_at?: string | null;
	content: ProgressBlock[];
}

const isUnfinished = (block: ProgressBlock): boolean => !block.finished_at;

/**
 * Derive the live phase of an assistant reply for progress UI.
 *
 * Returns `null` when the message is not a running assistant reply.
 */
export function getReplyProgressPhase(
	message: ProgressMessage,
): ReplyProgressPhase | null {
	if (message.role !== 'assistant' || message.finished_at) {
		return null;
	}

	const content = message.content ?? [];
	if (content.some((block) => block.type === 'thinking' && isUnfinished(block))) {
		return 'thinking';
	}

	const finishedResultIds = new Set(
		content
			.filter(
				(block) =>
					block.type === 'tool_result' &&
					block.state !== 'running' &&
					Boolean(block.finished_at),
			)
			.map((block) => block.id)
			.filter((id): id is string => Boolean(id)),
	);
	const waitingForTool = content.some((block) => {
		if (block.type === 'tool_result' && (block.state === 'running' || isUnfinished(block))) {
			return true;
		}
		if (block.type !== 'tool_call') {
			return false;
		}
		if (block.id) {
			return !finishedResultIds.has(block.id);
		}
		return isUnfinished(block);
	});
	if (waitingForTool) {
		return 'tool';
	}

	if (content.some((block) => block.type === 'text' && isUnfinished(block))) {
		return 'writing';
	}

	return 'preparing';
}

/** Keep a thinking block expanded only while it is still streaming. */
export function shouldAutoExpandThinking(block: {
	finished_at?: string | null;
}): boolean {
	return !block.finished_at;
}
