<script lang="ts">
	import { Clock, Pause, Play, Radar, Trash2 } from '@lucide/svelte';
	import { api, type ScheduledSweep } from '#lib/api.ts';
	import { CAREERS, FIELDS } from '#lib/careers.ts';
	import { ago, fromNow, label } from '#lib/format.ts';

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

	function cadenceText(row: ScheduledSweep): string {
		if (row.daily_at) return `Daily at ${row.daily_at} UTC`;
		const minutes = row.interval_minutes ?? 1440;
		return cadenceLabel[minutes] ?? `Every ${minutes}m`;
	}

	function statusLine(row: ScheduledSweep): string {
		if (row.last_status === 'running') return 'Running now';
		if (!row.enabled) return 'Paused';
		if (row.last_error && row.last_status === 'error') return row.last_error;
		const bits = [
			row.last_run_at ? `Last ${ago(row.last_run_at)}` : 'Never run',
			row.next_run_at && row.enabled ? `Next ${fromNow(row.next_run_at)}` : ''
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
			const created = await api.createSweepSchedule({
				region,
				skill: career,
				arrangement,
				interval_minutes: cadence,
				title_only: true
			});
			note = `Scout will sweep ${created.skill} in ${created.region} on a ${cadenceText(created).toLowerCase()} cadence.`;
			try {
				await refresh();
			} catch {
				schedules = [created, ...schedules.filter((row) => row.id !== created.id)];
			}
		} catch (error) {
			note = error instanceof Error ? error.message : 'Could not save schedule.';
		} finally {
			busy = false;
		}
	}

	async function toggle(row: ScheduledSweep) {
		note = '';
		try {
			await api.patchSweepSchedule(row.id, { enabled: !row.enabled });
			await refresh();
		} catch (error) {
			note = error instanceof Error ? error.message : 'Could not update that schedule.';
		}
	}

	async function runNow(row: ScheduledSweep) {
		note = '';
		try {
			await api.runSweepSchedule(row.id);
			note = `Scout is running ${row.skill} / ${row.region} now.`;
			await refresh();
		} catch (error) {
			note = error instanceof Error ? error.message : 'Run now failed.';
		}
	}

	async function remove(row: ScheduledSweep) {
		note = '';
		try {
			await api.deleteSweepSchedule(row.id);
			schedules = schedules.filter((item) => item.id !== row.id);
			await refresh();
		} catch (error) {
			note = error instanceof Error ? error.message : 'Could not delete that schedule.';
		}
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
						<span class="small muted">{row.region} · {label(row.arrangement)} · {cadenceText(row)}</span>
						<span class="small" class:error-text={row.last_status === 'error' && Boolean(row.last_error)}>{statusLine(row)}</span>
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