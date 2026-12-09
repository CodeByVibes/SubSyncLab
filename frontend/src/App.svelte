<script lang="ts">
  import { api, isActive, isRestored, type Entry, type Job, type Track } from './lib/api'
  import Icon from './lib/Icon.svelte'
  import JobCard from './lib/JobCard.svelte'
  import Player from './lib/Player.svelte'
  import Library from './lib/Library.svelte'
  import SyncPanel from './lib/SyncPanel.svelte'

  let selected = $state<Entry | null>(null)
  let jobs = $state<Job[]>([])
  let player = $state<{ video: string; tracks: Track[] } | null>(null)
  let offline = $state(false)

  async function refresh() {
    try {
      jobs = await api.jobs()
      offline = false
    } catch {
      offline = true
    }
  }

  function upsert(job: Job) {
    jobs = [job, ...jobs.filter((j) => j.id !== job.id)]
  }

  // Poll quickly while something is running, lazily otherwise.
  $effect(() => {
    let timer: ReturnType<typeof setTimeout>
    const tick = async () => {
      await refresh()
      timer = setTimeout(tick, jobs.some(isActive) ? 1000 : 8000)
    }
    tick()
    return () => clearTimeout(timer)
  })

  const openPlayer = (video: string, tracks: Track[]) => (player = { video, tracks })

  const finished = $derived(jobs.filter((j) => !isActive(j)))

  async function clearFinished() {
    const restorable = finished.filter((j) => j.backups.length && !isRestored(j)).length
    const note = restorable
      ? `\n\n${restorable} of them can still be restored from here. After clearing, you can only restore by renaming the .bak files yourself.`
      : ''
    if (!confirm(`Clear ${finished.length} finished job(s) from the list? Subtitle files on disk are not touched.${note}`)) return
    try {
      await api.clearJobs()
    } finally {
      await refresh()
    }
  }

  const active = $derived(jobs.filter(isActive).length)
</script>

<header class="border-b border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
  <div class="mx-auto flex h-12 max-w-7xl items-center gap-3 px-4 sm:px-6">
    <span class="flex size-6 items-center justify-center rounded bg-neutral-900 text-accent dark:bg-neutral-800"><Icon name="lines" /></span>
    <h1 class="text-[15px] font-semibold tracking-tight">SubSyncLab</h1>
    <span class="hidden text-sm text-neutral-500 sm:inline">Subtitle sync for your library</span>
    {#if offline}
      <span class="ml-auto flex items-center gap-1.5 text-xs text-red-600 dark:text-red-400"><span class="size-1.5 rounded-full bg-red-500"></span>Can't reach the server</span>
    {/if}
  </div>
</header>

<div class="mx-auto flex max-w-7xl flex-col px-4 py-5 sm:px-6">
  <main class="grid flex-1 gap-5 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
    <div class="flex max-h-[55vh] min-h-0 flex-col lg:sticky lg:top-5 lg:h-[calc(100vh-5.5rem)] lg:max-h-none">
      <Library {selected} onselect={(entry) => (selected = entry)} />
    </div>

    <div class="space-y-5">
      <SyncPanel video={selected} onsubmitted={upsert} onpreview={openPlayer} />

      <section>
        <div class="mb-2 flex items-center gap-3">
          <h2 class="text-sm font-semibold">Jobs</h2>
          {#if active}<span class="text-xs text-neutral-500 tabular-nums">{active} active</span>{/if}
          <span class="ml-auto flex items-center gap-3">
            <a class="text-xs text-neutral-500 underline-offset-2 hover:text-neutral-800 hover:underline dark:hover:text-neutral-200" href={api.logUrl} download>Download log</a>
            <button class="btn" disabled={!finished.length} onclick={clearFinished}>Clear finished</button>
          </span>
        </div>
        {#if jobs.length}
          <div class="panel divide-y divide-neutral-200 dark:divide-neutral-800">
            {#each jobs as job (job.id)}
              <JobCard {job} onchange={upsert} onpreview={openPlayer} />
            {/each}
          </div>
        {:else}
          <p class="rounded-lg border border-dashed border-neutral-300 p-6 text-center text-sm text-neutral-500 dark:border-neutral-700">Nothing synced yet.</p>
        {/if}
      </section>
    </div>
  </main>
</div>

{#if player}
  <Player video={player.video} tracks={player.tracks} onsubmitted={upsert} onclose={() => (player = null)} />
{/if}
