<script lang="ts">
	import { Send, X } from '@lucide/svelte';
	import { api, type CaseDetail } from '#lib/api.ts';

	let {
		detail,
		onchange
	}: { detail: CaseDetail; onchange: (next: CaseDetail) => void } = $props();
	const c = $derived(detail.case);
	const vet = $derived(c.vet);
	const issues = $derived(vet?.issues ?? []);
	const gaps = $derived(c.cv?.gaps ?? []);
	let busy = $state(false);
	let error = $state('');
	const dedupedGaps = $derived([...new Set(gaps)]);

	async function act(kind: 'submit' | 'decline') {
		const caseId = c.case_id;
		busy = true;
		error = '';
		try {
			const next = await (kind === 'submit' ? api.submitApplication(caseId) : api.declineApplication(caseId));
			if (next.case.case_id === caseId) onchange(next);
		} catch (e) {
			error = (e as Error).message;
		} finally {
			busy = false;
		}
	}
</script>

<div class="review">
	<p class="lead"><b>Review before Clerk submits.</b> Nothing is sent until you confirm.</p>
	{#if issues.length}
		<ul class="issues">
			{#each issues as issue (issue.message)}
				<li class={issue.kind}>
					<b>{issue.message}</b>
					{#if issue.detail}<span class="small faint">{issue.detail}</span>{/if}
				</li>
			{/each}
		</ul>
	{/if}
	{#if gaps.length}
		<p class="section-label">CV gaps Tailor called out</p>
		<ul>{#each dedupedGaps as gap, i (i)}<li>{gap}</li>{/each}</ul>
	{/if}
	{#if error}<p class="small error-text">{error}</p>{/if}
	<div class="row actions">
		<button class="btn" disabled={busy || !detail.waiting} onclick={() => act('decline')}><X size={14} /> Skip this role</button>
		<button class="btn primary" disabled={busy || !detail.waiting} onclick={() => act('submit')}>
			Submit application <Send size={14} />
		</button>
	</div>
</div>

<style>
	.review {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 12px;
		border-radius: var(--radius);
		background: var(--amber-bg);
		border: 1px solid #f3d9a8;
	}
	.lead {
		color: var(--amber);
	}
	.issues {
		margin: 0;
		padding-left: 18px;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.issues li {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.issues li.knockout,
	.issues li.stale {
		color: var(--red);
	}
	.actions {
		justify-content: flex-end;
		gap: 8px;
	}
	ul {
		margin: 0;
		padding-left: 18px;
	}
</style>