<script lang="ts">
	import { Clock, Pause, Play, Radar, Trash2 } from '@lucide/svelte';
	import { api, type ScheduledSweep } from '#lib/api.ts';
	import { CAREERS, FIELDS } from '#lib/careers.ts';
	import { ago, label } from '#lib/format.ts';

	let {
		schedules = $bindable([]),
		regions,
		arrangements
	}: {
		schedules: ScheduledSweep[];
		regions: { name: string; countries: string[] }[];
		arrangements: string[];
	} = $props();

	let region = $state('Germany');
	let field = $state('Tech');
	let career = $state(CAREERS.Tech[0]);
	let arrangement = $state('any');
	let cadence = $state(360);
	let note = $state('');
	let busy = $state(false);

	const careers = $derived(CAREERS[field]);
	const cadenceLabel: Record<number, string> = { 360: 'Every 6h', 720: 'Every 12h', 1440: 'Every 24h' };

	$effect(() => {
		if (!careers.includes(career)) career = careers[0];
	});

	function statusLine(row: ScheduledSweep): string {
		if (row.last_status === 'running') return 'Running now';
		if (!row.enabled) return 'Paused';
		if (row.last_error) return row.last_error;
		const bits = [
			row.last_run_at ? `Last ${ago(row.last_run_at)}` : 'Never run',
			row.next_run_at && row.enabled ? `Next ${ago(row.next_run_at)}` : ''
		].filter(Boolean);
		return bits.join(' · ');
	}

	async function refresh() {
		schedules = (await api.sweepSchedules()).schedules;
	}

	async function create(event: SubmitEvent) {
		event.preventDefault();
		busy = true;
		note = '';
		try {
			await api.createSweepSchedule({
				region,
				skill: career,
				arrangement,
				interval_minutes: cadence,
				title_only: true
			});
			await refresh();
			note = `Scout will sweep ${career} in ${region} on a ${cadenceLabel[cadence].toLowerCase()} cadence.`;
		} catch (error) {
			note = error instanceof Error ? error.message : 'Could not save schedule.';
		} finally {
			busy = false;
		}
	}

	async function toggle(row: ScheduledSweep) {
		await api.patchSweepSchedule(row.id, { enabled: !row.enabled });
		await refresh();
	}

	async function runNow(row: ScheduledSweep) {
		try {
			await api.runSweepSchedule(row.id);
			note = `Scout is running ${row.skill} / ${row.region} now.`;
			await refresh();
		} catch (error) {
			note = error instanceof Error ? error.message : 'Run now failed.';
		}
	}

	async function remove(row: ScheduledSweep) {
		await api.deleteSweepSchedule(row.id);
		await refresh();
	}
</script>

<section class="card schedules">
	<header class="row between">
		<div>
			<h2><Clock size={16} /> Scheduled sweeps</h2>
			<p class="small muted">Automatic Scout sweeps on a fixed cadence.</p>
		</div>
	</header>

	<form class="form row wrap" onsubmit={create}>
		<select class="wide" bind:value={region} aria-label="Region">
			<optgroup label="Continents">
				{#each regions as group (group.name)}<option value={group.name}>{group.name}</option>{/each}
			</optgroup>
			{#each regions as group (group.name)}
				<optgroup label={group.name}>
					{#each group.countries as country (country)}<option value={country}>{country}</option>{/each}
				</optgroup>
			{/each}
		</select>
		<select bind:value={field} aria-label="Field">{#each FIELDS as name (name)}<option>{name}</option>{/each}</select>
		<select class="wider" bind:value={career} aria-label="Career">{#each careers as name (name)}<option>{name}</option>{/each}</select>
		<select bind:value={arrangement} aria-label="Arrangement">{#each arrangements as a (a)}<option value={a}>{label(a)}</option>{/each}</select>
		<select bind:value={cadence} aria-label="Cadence">
			<option value={360}>{cadenceLabel[360]}</option>
			<option value={720}>{cadenceLabel[720]}</option>
			<option value={1440}>{cadenceLabel[1440]}</option>
		</select>
		<button class="btn primary" disabled={busy}>Add schedule</button>
	</form>

	{#if note}
		<p class="small muted">{note}</p>
	{/if}

	{#if schedules.length === 0}
		<p class="small faint">No schedules yet. Add one to keep Scout on the clock.</p>
	{:else}
		<ul class="list">
			{#each schedules as row (row.id)}
				<li class="row between item" class:paused={!row.enabled}>
					<div class="meta">
						<b>{row.skill}</b>
						<span class="small muted">{row.region} · {label(row.arrangement)} · {cadenceLabel[row.interval_minutes ?? 1440] ?? `Every ${row.interval_minutes}m`}</span>
						<span class="small" class:error-text={Boolean(row.last_error)}>{statusLine(row)}</span>
					</div>
					<div class="row actions">
						<button type="button" class="btn ghost" title={row.enabled ? 'Pause' : 'Resume'} onclick={() => toggle(row)}>
							{#if row.enabled}<Pause size={14} />{:else}<Play size={14} />{/if}
						</button>
						<button type="button" class="btn ghost" title="Run now" onclick={() => runNow(row)} disabled={row.last_status === 'running'}>
							<Radar size={14} />
						</button>
						<button type="button" class="btn ghost" title="Delete" onclick={() => remove(row)}>
							<Trash2 size={14} />
						</button>
					</div>
				</li>
			{/each}
		</ul>
	{/if}
</section>

<style>
	.schedules {
		padding: 14px;
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	h2 {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 15px;
		margin: 0;
	}
	.form {
		gap: 8px;
	}
	.form select {
		font-size: 13px;
	}
	.wide {
		min-width: 140px;
	}
	.wider {
		min-width: 160px;
	}
	.list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.item {
		padding: 10px 12px;
		border: 1px solid var(--line);
		border-radius: 10px;
		gap: 12px;
		align-items: flex-start;
	}
	.item.paused {
		opacity: 0.72;
	}
	.meta {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.actions {
		gap: 4px;
		flex-shrink: 0;
	}
	.btn.ghost {
		padding: 6px 8px;
		background: transparent;
		border: 1px solid var(--line);
	}
</style>