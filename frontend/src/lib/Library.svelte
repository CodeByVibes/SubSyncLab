<script lang="ts">
  import { api, basename, formatSize, type Entry, type Listing } from './api'

  let { selected, onselect }: { selected: Entry | null; onselect: (entry: Entry) => void } = $props()

  let listing = $state<Listing | null>(null)
  let results = $state<Entry[] | null>(null)
  let query = $state('')
  let loading = $state(false)
  let error = $state('')
  let timer: ReturnType<typeof setTimeout> | undefined

  async function browse(path?: string) {
    loading = true
    error = ''
    results = null
    query = ''
    try {
      listing = await api.browse(path)
    } catch (e) {
      error = (e as Error).message
    } finally {
      loading = false
    }
  }

  function onQuery() {
    clearTimeout(timer)
    if (!query.trim()) {
      results = null
      return
    }
    timer = setTimeout(async () => {
      try {
        results = await api.search(query)
        error = ''
      } catch (e) {
        error = (e as Error).message
      }
    }, 250)
  }

  $effect(() => {
    browse()
  })

  const entries = $derived(results ?? listing?.entries ?? [])
</script>

<section class="flex min-h-0 flex-col rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
  <div class="border-b border-slate-200 p-3 dark:border-slate-800">
    <input
      class="w-full rounded-lg border border-slate-300 bg-transparent px-3 py-2 text-sm outline-none focus:border-accent dark:border-slate-700"
      placeholder="Search your library…"
      bind:value={query}
      oninput={onQuery}
    />
    {#if listing && !results}
      <div class="mt-2 flex items-center gap-2 text-xs text-slate-500">
        {#if listing.parent}
          <button class="rounded px-1.5 py-0.5 hover:bg-slate-100 dark:hover:bg-slate-800" onclick={() => browse(listing!.parent!)}>
            ↑ up
          </button>
        {/if}
        <span class="truncate font-mono" title={listing.path}>{listing.path}</span>
      </div>
    {:else if results}
      <p class="mt-2 text-xs text-slate-500">{results.length} result{results.length === 1 ? '' : 's'}</p>
    {/if}
  </div>

  {#if error}
    <p class="p-3 text-sm text-red-600 dark:text-red-400">{error}</p>
  {/if}

  <ul class="min-h-0 flex-1 divide-y divide-slate-100 overflow-y-auto dark:divide-slate-800/70">
    {#each entries as entry (entry.path)}
      <li>
        <button
          class="flex w-full items-center gap-3 px-3 py-2.5 text-left text-sm hover:bg-slate-50 dark:hover:bg-slate-800/60 {selected?.path === entry.path
            ? 'bg-indigo-50 dark:bg-indigo-950/40'
            : ''}"
          onclick={() => (entry.kind === 'dir' ? browse(entry.path) : onselect(entry))}
        >
          <span class="w-5 shrink-0 text-center">{entry.kind === 'dir' ? '📁' : '🎬'}</span>
          <span class="min-w-0 flex-1">
            <span class="block truncate">{entry.name}</span>
            {#if results}
              <span class="block truncate font-mono text-xs text-slate-400">{basename(entry.path.slice(0, entry.path.lastIndexOf('/')))}</span>
            {/if}
          </span>
          {#if entry.kind === 'video'}
            <span class="shrink-0 text-xs text-slate-400">{formatSize(entry.size)}</span>
            <span
              class="shrink-0 rounded-full px-2 py-0.5 text-xs {entry.subtitles.length
                ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300'
                : 'bg-slate-100 text-slate-500 dark:bg-slate-800'}"
            >
              {entry.subtitles.length ? `${entry.subtitles.length} sub${entry.subtitles.length === 1 ? '' : 's'}` : 'no subs'}
            </span>
          {/if}
        </button>
      </li>
    {:else}
      {#if !loading && !error}
        <li class="p-6 text-center text-sm text-slate-400">{results ? 'No videos match.' : 'This folder has no videos or folders.'}</li>
      {/if}
    {/each}
  </ul>
</section>
