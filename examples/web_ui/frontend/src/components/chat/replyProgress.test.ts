import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
	getReplyProgressPhase,
	shouldAutoExpandThinking,
} from './replyProgress.ts';

describe('getReplyProgressPhase', () => {
	it('returns null for a finished assistant reply', () => {
		assert.equal(
			getReplyProgressPhase({
				role: 'assistant',
				finished_at: '2026-12-22T16:00:00.000Z',
				content: [{ type: 'text', finished_at: '2026-12-22T16:00:00.000Z' }],
			}),
			null,
		);
	});

	it('returns preparing when a running reply has no visible content yet', () => {
		assert.equal(
			getReplyProgressPhase({
				role: 'assistant',
				content: [],
			}),
			'preparing',
		);
	});

	it('returns thinking while a thinking block is still streaming', () => {
		assert.equal(
			getReplyProgressPhase({
				role: 'assistant',
				content: [{ type: 'thinking', thinking: 'looking up identity' }],
			}),
			'thinking',
		);
	});

	it('returns tool while a tool call is waiting for its result', () => {
		assert.equal(
			getReplyProgressPhase({
				role: 'assistant',
				content: [
					{
						type: 'thinking',
						finished_at: '2026-12-22T16:00:01.000Z',
					},
					{ type: 'tool_call', id: 'call-1', name: 'platform_whoami' },
				],
			}),
			'tool',
		);
	});

	it('returns writing while the visible answer is still streaming', () => {
		assert.equal(
			getReplyProgressPhase({
				role: 'assistant',
				content: [
					{
						type: 'thinking',
						finished_at: '2026-12-22T16:00:01.000Z',
					},
					{ type: 'text', text: '你是' },
				],
			}),
			'writing',
		);
	});
});

describe('shouldAutoExpandThinking', () => {
	it('expands thinking while the block is still running', () => {
		assert.equal(shouldAutoExpandThinking({}), true);
	});

	it('collapses thinking after the block finishes', () => {
		assert.equal(
			shouldAutoExpandThinking({ finished_at: '2026-12-22T16:00:02.000Z' }),
			false,
		);
	});
});
