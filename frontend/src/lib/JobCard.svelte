<script lang="ts">
  import Icon from './Icon.svelte'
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

  const dot: Record<string, string> = {
    queued: 'bg-neutral-400',
    running: 'bg-accent animate-pulse',
    succeeded: 'bg-emerald-500',
    failed: 'bg-red-500',
    cancelled: 'bg-neutral-400',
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

</script>

<article class="p-4">
  <div class="flex items-start gap-3">
    <div class="min-w-0 flex-1">
      <p class="truncate text-sm font-medium" title={job.video_path}>{basename(job.video_path)}</p>
      <p class="truncate text-xs text-neutral-500" title={job.subtitle_path}>
        {basename(job.subtitle_path)} · <span class="font-mono">{job.tool}{job.tool === 'shift' ? ` ${job.options.shift_ms} ms` : ''}</span>
      </p>
    </div>
    <span class="flex shrink-0 items-center gap-1.5 text-xs text-neutral-600 capitalize dark:text-neutral-300">
      <span class="size-2 rounded-full {dot[job.status]}"></span>{job.status}
    </span>
  </div>

  {#if job.status === 'running' || job.status === 'queued'}
    <div class="mt-3 h-1 overflow-hidden rounded-full bg-neutral-200 dark:bg-neutral-800">
      <div class="h-full bg-accent transition-all duration-500" style="width: {job.status === 'queued' ? 0 : job.progress}%"></div>
    </div>
    <p class="mt-1 text-xs text-neutral-500 tabular-nums">{job.status === 'queued' ? 'Waiting for a free slot' : `${Math.round(job.progress)}%`}</p>
  {:else if job.status === 'succeeded'}
    <p class="mt-2 truncate text-xs text-neutral-500" title={job.output_path ?? ''}>
      Saved as <span class="font-mono text-neutral-700 dark:text-neutral-300">{basename(job.output_path ?? '')}</span> · {formatDuration(job.elapsed_ms)}
    </p>
    {#if job.needs_review}
      <p class="mt-2 border-l-2 border-amber-500 pl-2.5 text-xs text-amber-800 dark:text-amber-300">
        The engine isn't confident in this result. Check the timing before keeping it.
      </p>
    {/if}
  {:else if job.message}
    <p class="mt-2 text-xs {job.status === 'failed' ? 'text-red-700 dark:text-red-400' : 'text-neutral-500'}">{job.message}</p>
  {/if}

  {#if error}<p class="mt-2 text-xs text-red-600 dark:text-red-400">{error}</p>{/if}

  <div class="mt-3 flex flex-wrap gap-2">
    {#if isActive(job)}
      <button class="btn" disabled={busy} onclick={() => act(() => api.cancel(job.id))}>Cancel</button>
    {/if}
    {#if job.status === 'succeeded'}
      {#if job.output_path && !isRestored(job)}
        <button class="btn" onclick={preview}><Icon name="play" class="size-3" /> Preview</button>
      {/if}
      <a class="btn" href={api.downloadUrl(job.id)} download>Download</a>
      {#if job.backups.length}
        <button class="btn" disabled={busy} onclick={() => act(() => api.restore(job.id))}>Restore original</button>
      {/if}
    {/if}
    <button class="btn ml-auto" onclick={() => (open = !open)}>{open ? 'Hide log' : 'Log'}</button>
  </div>

  {#if open}
    <pre bind:this={logBox} class="mt-3 max-h-56 overflow-auto rounded-md bg-neutral-950 p-3 font-mono text-[11px] leading-relaxed whitespace-pre-wrap text-neutral-300 dark:border dark:border-neutral-800">{logs.map((r) => r.line).join('\n') || 'No output yet.'}</pre>
  {/if}
</article>
