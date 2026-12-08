<script lang="ts">
  import { api, isActive, isRestored, type Entry, type Job, type Track } from './lib/api'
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

<div class="mx-auto flex min-h-screen max-w-7xl flex-col px-4 py-6 sm:px-6">
  <header class="mb-6 flex items-baseline gap-3">
    <h1 class="text-xl font-semibold tracking-tight">SubSync<span class="text-accent">Lab</span></h1>
    <span class="text-sm text-slate-400">Subtitle sync for your library</span>
    {#if offline}<span class="ml-auto rounded-full bg-red-100 px-3 py-0.5 text-xs text-red-700 dark:bg-red-950 dark:text-red-300">Can't reach the server</span>{/if}
  </header>

  <main class="grid flex-1 gap-6 lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
    <div class="flex max-h-[55vh] min-h-0 flex-col lg:sticky lg:top-6 lg:h-[calc(100vh-7rem)] lg:max-h-none">
      <Library {selected} onselect={(entry) => (selected = entry)} />
    </div>

    <div class="space-y-6">
      <SyncPanel video={selected} onsubmitted={upsert} onpreview={openPlayer} />

      <section>
        <h2 class="mb-3 flex items-center gap-2 text-sm font-medium text-slate-500">
          Jobs
          {#if active}<span class="rounded-full bg-indigo-100 px-2 text-xs text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">{active} active</span>{/if}
          <span class="ml-auto flex items-center gap-2">
            <a class="text-xs text-slate-400 hover:text-slate-600 dark:hover:text-slate-200" href={api.logUrl} download>Download log</a>
            <button
              class="rounded-md border border-slate-300 px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-40 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              disabled={!finished.length}
              onclick={clearFinished}>Clear finished</button>
          </span>
        </h2>
        <div class="space-y-3">
          {#each jobs as job (job.id)}
            <JobCard {job} onchange={upsert} onpreview={openPlayer} />
          {:else}
            <p class="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-slate-400 dark:border-slate-700">Nothing synced yet.</p>
          {/each}
        </div>
      </section>
    </div>
  </main>
</div>

{#if player}
  <Player video={player.video} tracks={player.tracks} onsubmitted={upsert} onclose={() => (player = null)} />
{/if}
