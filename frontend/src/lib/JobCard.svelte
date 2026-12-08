<script lang="ts">
  import { api, basename, formatDuration, isActive, isRestored, type Job, type LogRow, type Track } from './api'

  let {
    job,
    onchange,
    onpreview,
  }: { job: Job; onchange: (job: Job) => void; onpreview: (video: string, tracks: Track[]) => void } = $props()

  let open = $state(false)
  let logs = $state<LogRow[]>([])
  let busy = $state(false)
  let error = $state('')
  let logBox: HTMLElement | undefined = $state()

  const tone: Record<string, string> = {
    queued: 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300',
    running: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300',
    succeeded: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300',
    failed: 'bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300',
    cancelled: 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300',
  }

  // Live log while the card is open: stream running jobs, fetch finished ones once.
  $effect(() => {
    if (!open) return
    logs = []
    if (!isActive(job)) {
      api.logs(job.id).then((rows) => (logs = rows))
      return
    }
    const source = new EventSource(`/api/jobs/${job.id}/events`)
    source.addEventListener('log', (e) => {
      logs = [...logs, JSON.parse((e as MessageEvent).data)]
    })
    source.addEventListener('end', () => source.close())
    return () => source.close()
  })

  $effect(() => {
    logs.length
    if (logBox) logBox.scrollTop = logBox.scrollHeight
  })

  async function act(fn: () => Promise<Job>) {
    busy = true
    error = ''
    try {
      onchange(await fn())
    } catch (e) {
      error = (e as Error).message
    } finally {
      busy = false
    }
  }

  function preview() {
    const tracks: Track[] = [{ label: `Synced · ${basename(job.output_path ?? '')}`, path: job.output_path ?? '', editable: true }]
    for (const b of job.backups) tracks.push({ label: `Before sync · ${basename(b.backup)}`, path: b.backup, editable: false })
    if (!job.backups.length && job.subtitle_path !== job.output_path)
      tracks.push({ label: `Input · ${basename(job.subtitle_path)}`, path: job.subtitle_path, editable: false })
    onpreview(job.video_path, tracks)
  }

  const btn = 'rounded-md border border-slate-300 px-2.5 py-1 text-xs hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:hover:bg-slate-800'
</script>

<article class="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
  <div class="flex items-start gap-3">
    <div class="min-w-0 flex-1">
      <p class="truncate text-sm font-medium" title={job.video_path}>{basename(job.video_path)}</p>
      <p class="truncate text-xs text-slate-400" title={job.subtitle_path}>
        {basename(job.subtitle_path)} · {job.tool}{job.tool === 'shift' ? ` ${job.options.shift_ms} ms` : ''}
      </p>
    </div>
    <span class="shrink-0 rounded-full px-2.5 py-0.5 text-xs {tone[job.status]}">{job.status}</span>
  </div>

  {#if job.status === 'running' || job.status === 'queued'}
    <div class="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
      <div class="h-full rounded-full bg-accent transition-all duration-500" style="width: {job.status === 'queued' ? 0 : job.progress}%"></div>
    </div>
    <p class="mt-1 text-xs text-slate-400">{job.status === 'queued' ? 'Waiting for a free slot' : `${Math.round(job.progress)}%`}</p>
  {:else if job.status === 'succeeded'}
    <p class="mt-2 truncate text-xs text-slate-500" title={job.output_path ?? ''}>
      Saved as <span class="font-mono">{basename(job.output_path ?? '')}</span> · {formatDuration(job.elapsed_ms)}
    </p>
    {#if job.needs_review}
      <p class="mt-2 rounded-md bg-amber-50 px-2.5 py-1.5 text-xs text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
        The engine isn't confident in this result. Check the timing before keeping it.
      </p>
    {/if}
  {:else if job.message}
    <p class="mt-2 text-xs text-slate-500">{job.message}</p>
  {/if}

  {#if error}<p class="mt-2 text-xs text-red-600 dark:text-red-400">{error}</p>{/if}

  <div class="mt-3 flex flex-wrap gap-2">
    {#if isActive(job)}
      <button class={btn} disabled={busy} onclick={() => act(() => api.cancel(job.id))}>Cancel</button>
    {/if}
    {#if job.status === 'succeeded'}
      {#if job.output_path && !isRestored(job)}
        <button class={btn} onclick={preview}>▶ Preview</button>
      {/if}
      <a class={btn} href={api.downloadUrl(job.id)} download>Download</a>
      {#if job.backups.length}
        <button class={btn} disabled={busy} onclick={() => act(() => api.restore(job.id))}>Restore original</button>
      {/if}
    {/if}
    <button class="{btn} ml-auto" onclick={() => (open = !open)}>{open ? 'Hide log' : 'Log'}</button>
  </div>

  {#if open}
    <pre bind:this={logBox} class="mt-3 max-h-56 overflow-auto rounded-lg bg-slate-950 p-3 font-mono text-[11px] leading-relaxed text-slate-300">{logs.map((r) => r.line).join('\n') || 'No output yet.'}</pre>
  {/if}
</article>
