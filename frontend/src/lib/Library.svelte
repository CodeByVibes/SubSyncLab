<script lang="ts">
  import { api, basename, formatSize, type Entry, type Listing } from './api'
  import Icon from './Icon.svelte'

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

<section class="panel flex min-h-0 flex-1 flex-col overflow-hidden">
  <div class="border-b border-neutral-200 p-3 dark:border-neutral-800">
    <div class="relative">
      <Icon name="search" class="pointer-events-none absolute top-1/2 left-2.5 -translate-y-1/2 text-neutral-400" />
      <input class="field pl-8" placeholder="Search your library" bind:value={query} oninput={onQuery} />
    </div>
    {#if listing && !results}
      <div class="mt-2 flex h-6 items-center gap-2 text-xs text-neutral-500">
        {#if listing.parent}
          <button class="btn px-1.5 py-0.5" onclick={() => browse(listing!.parent!)} title="Up one folder" aria-label="Up one folder">
            <Icon name="up" class="size-3.5" />
          </button>
        {/if}
        <span class="truncate font-mono" title={listing.path}>{listing.path}</span>
      </div>
    {:else if results}
      <p class="mt-2 flex h-6 items-center text-xs text-neutral-500">{results.length} result{results.length === 1 ? '' : 's'}</p>
    {/if}
  </div>

  {#if error}
    <p class="p-3 text-sm text-red-600 dark:text-red-400">{error}</p>
  {/if}

  <ul class="min-h-0 flex-1 overflow-y-auto py-1">
    {#each entries as entry (entry.path)}
      {const isSelected = $derived(selected?.path === entry.path)}
      <li>
        <button
          class="relative flex w-full items-center gap-3 px-3 py-2 text-left text-sm hover:bg-neutral-100 dark:hover:bg-neutral-800/70 {isSelected
            ? 'bg-neutral-100 font-medium before:absolute before:inset-y-1 before:left-0 before:w-[3px] before:rounded-r before:bg-accent dark:bg-neutral-800'
            : ''}"
          onclick={() => (entry.kind === 'dir' ? browse(entry.path) : onselect(entry))}
        >
          <Icon name={entry.kind === 'dir' ? 'folder' : 'film'} class="text-neutral-400" />
          <span class="min-w-0 flex-1">
            <span class="block truncate">{entry.name}</span>
            {#if results}
              <span class="block truncate font-mono text-xs font-normal text-neutral-500">{basename(entry.path.slice(0, entry.path.lastIndexOf('/')))}</span>
            {/if}
          </span>
          {#if entry.kind === 'video'}
            <span class="shrink-0 text-xs font-normal text-neutral-500 tabular-nums">{formatSize(entry.size)}</span>
            <span class="w-14 shrink-0 text-right text-xs font-normal tabular-nums {entry.subtitles.length ? 'text-neutral-700 dark:text-neutral-300' : 'text-neutral-400 dark:text-neutral-600'}">
              {entry.subtitles.length ? `${entry.subtitles.length} sub${entry.subtitles.length === 1 ? '' : 's'}` : 'no subs'}
            </span>
          {/if}
        </button>
      </li>
    {:else}
      {#if !loading && !error}
        <li class="p-6 text-center text-sm text-neutral-500">{results ? 'No videos match.' : 'This folder has no videos or folders.'}</li>
      {/if}
    {/each}
  </ul>
</section>
