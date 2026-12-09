<script lang="ts">
  import Icon from './Icon.svelte'
  import { api, formatSize, TOOLS, type Entry, type Job, type JobCreate, type SubtitleInfo, type Track } from './api'

  let {
    video,
    onsubmitted,
    onpreview,
  }: { video: Entry | null; onsubmitted: (job: Job) => void; onpreview: (video: string, tracks: Track[]) => void } = $props()

  let source = $state<'library' | 'upload'>('library')
  let chosen = $state<SubtitleInfo | null>(null)
  let file = $state<File | null>(null)
  let tool = $state('alass')
  let lang = $state('')
  let untagged = $state(false)
  let encoding = $state('')
  let embedded = $state<'auto' | 'on' | 'off'>('auto')
  let whisper = $state(false)
  let shiftMs = $state(0)
  let busy = $state(false)
  let error = $state('')
  let dragging = $state(false)
  let uploaded: { file: File; id: string; path: string } | null = null // reused by submit

  async function ensureUpload(f: File) {
    if (uploaded?.file !== f) {
      const r = await api.uploadSubtitle(f)
      uploaded = { file: f, id: r.upload_id, path: r.path }
    }
    return uploaded
  }

  async function preview() {
    if (!video) return
    error = ''
    try {
      const tracks: Track[] = video.subtitles.map((s) => ({ label: s.name, path: s.path, editable: true }))
      if (source === 'upload' && file) {
        const up = await ensureUpload(file)
        tracks.unshift({ label: `Uploaded · ${file.name}`, path: up.path, editable: false })
      }
      onpreview(video.path, tracks)
    } catch (e) {
      error = (e as Error).message
    }
  }

  // Pick sensible defaults whenever another video is selected.
  $effect(() => {
    const subs = video?.subtitles ?? []
    chosen = subs.find((s) => s.lang && !s.flags.length) ?? subs[0] ?? null
    source = subs.length ? 'library' : 'upload'
    file = null
    error = ''
  })

  // A subtitle that already carries a language tag keeps it; otherwise the user decides.
  const needsLang = $derived(source === 'upload' ? true : chosen != null && !chosen.lang)
  const langOk = $derived(!needsLang || untagged || /^[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,4})?$/.test(lang.trim()))
  const hasSubtitle = $derived(source === 'upload' ? file != null : chosen != null)
  const toolInfo = $derived(TOOLS.find((t) => t.id === tool))
  const canSubmit = $derived(video != null && hasSubtitle && langOk && !busy)

  function guessLang(name: string): string {
    const m = name.match(/\.([A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,4})?)\.[^.]+$/)
    return m ? m[1] : ''
  }

  function pick(f: File | undefined) {
    if (!f) return
    file = f
    lang = guessLang(f.name)
    untagged = false
  }

  async function submit() {
    if (!video) return
    busy = true
    error = ''
    try {
      const options: JobCreate['options'] = { config: {} }
      if (encoding && tool !== 'suba') options.encoding = encoding // suba always writes UTF-8
      if (embedded !== 'auto') options.embedded_subtitles = embedded === 'on'
      if (tool === 'shift') options.shift_ms = Number(shiftMs) || 0
      if (tool === 'lapse' && whisper) options.config = { lapse_use_whisper: true }
      if (needsLang) options.lang = untagged ? '' : lang.trim()

      const payload: JobCreate = { video_path: video.path, tool, options }
      if (source === 'upload') payload.upload_id = (await ensureUpload(file!)).id
      else payload.subtitle_path = chosen!.path
      onsubmitted(await api.createJob(payload))
    } catch (e) {
      error = (e as Error).message
    } finally {
      busy = false
    }
  }

  const segment = (on: boolean) =>
    `rounded px-3 py-1 text-sm disabled:opacity-40 ${on ? 'bg-white font-medium shadow-sm dark:bg-neutral-700' : 'text-neutral-600 hover:text-neutral-900 dark:text-neutral-400 dark:hover:text-neutral-100'}`
</script>

<section class="panel">
  {#if !video}
    <div class="flex flex-col items-center gap-2 px-6 py-14 text-center">
      <Icon name="film" class="size-6 text-neutral-300 dark:text-neutral-600" />
      <p class="text-sm text-neutral-500">Pick a video from your library to sync its subtitles.</p>
    </div>
  {:else}
    <div class="flex items-start gap-3 border-b border-neutral-200 px-5 py-4 dark:border-neutral-800">
      <div class="min-w-0 flex-1">
        <h2 class="truncate text-base font-semibold" title={video.name}>{video.name}</h2>
        <p class="text-xs text-neutral-500 tabular-nums">{formatSize(video.size)}</p>
      </div>
      <button class="btn py-1.5" onclick={preview}><Icon name="play" class="size-3" /> Preview</button>
    </div>

    <div class="space-y-5 p-5">
      <div>
        <div class="flex items-center justify-between gap-3">
          <span class="label">Subtitle to fix</span>
          <div class="inline-flex rounded-md bg-neutral-100 p-0.5 dark:bg-neutral-800">
            <button class={segment(source === 'library')} disabled={!video.subtitles.length} onclick={() => (source = 'library')}>Next to the video</button>
            <button class={segment(source === 'upload')} onclick={() => (source = 'upload')}>Upload a file</button>
          </div>
        </div>

        {#if source === 'library'}
          <ul class="mt-2 divide-y divide-neutral-200 rounded-md border border-neutral-200 dark:divide-neutral-800 dark:border-neutral-800">
            {#each video.subtitles as sub (sub.path)}
              <li>
                <label class="flex items-center gap-3 px-3 py-2 text-sm {chosen?.path === sub.path ? 'bg-neutral-50 dark:bg-neutral-800/60' : 'hover:bg-neutral-50 dark:hover:bg-neutral-800/40'}">
                  <input type="radio" name="sub" checked={chosen?.path === sub.path} onchange={() => (chosen = sub)} />
                  <span class="min-w-0 flex-1 truncate">{sub.name}</span>
                  {#if sub.lang}<span class="tag">{sub.lang}</span>{/if}
                  {#each sub.flags as flag}<span class="tag border-amber-300 text-amber-800 dark:border-amber-800 dark:text-amber-300">{flag}</span>{/each}
                </label>
              </li>
            {/each}
          </ul>
        {:else}
          <label
            class="mt-2 flex cursor-pointer flex-col items-center gap-2 rounded-md border border-dashed px-4 py-6 text-sm text-neutral-500 {dragging ? 'border-accent bg-amber-50/60 dark:bg-amber-950/20' : 'border-neutral-300 hover:border-neutral-400 dark:border-neutral-700'}"
            ondragover={(e) => { e.preventDefault(); dragging = true }}
            ondragleave={() => (dragging = false)}
            ondrop={(e) => { e.preventDefault(); dragging = false; pick(e.dataTransfer?.files[0]) }}
          >
            <input class="hidden" type="file" accept=".srt,.ass,.ssa,.vtt,.sub,.sbv,.smi" onchange={(e) => pick(e.currentTarget.files?.[0])} />
            <Icon name="upload" class="size-5 text-neutral-400" />
            {#if file}<strong class="font-medium text-neutral-900 dark:text-neutral-100">{file.name}</strong>{:else}Drop a subtitle here, or click to choose{/if}
          </label>
        {/if}

        {#if needsLang && hasSubtitle}
          <div class="mt-3 flex items-end gap-3">
            <div class="w-40">
              <label class="label" for="lang">Language code</label>
              <input id="lang" class="field mt-1" placeholder="en, swe, pt-BR" bind:value={lang} disabled={untagged} />
            </div>
            <label class="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" bind:checked={untagged} /> No language tag</label>
          </div>
          <p class="mt-1 text-xs text-neutral-500">Used in the result's filename, e.g. <span class="font-mono">{video.name.replace(/\.[^.]+$/, '')}.{untagged ? '' : lang || 'xx'}.srt</span></p>
        {/if}
      </div>

      <div class="grid gap-4 sm:grid-cols-2">
        <div>
          <label class="label" for="tool">Method</label>
          <select id="tool" class="field mt-1" bind:value={tool}>
            {#each TOOLS as t}<option value={t.id}>{t.label}</option>{/each}
          </select>
          <p class="mt-1 text-xs text-neutral-500">{toolInfo?.hint}</p>
        </div>
        {#if tool === 'shift'}
          <div>
            <label class="label" for="shift">Shift (ms)</label>
            <input id="shift" type="number" step="100" class="field mt-1 tabular-nums" bind:value={shiftMs} />
            <p class="mt-1 text-xs text-neutral-500">Negative = earlier, positive = later.</p>
          </div>
        {:else if tool !== 'suba'}
          <div>
            <label class="label" for="enc">Output encoding</label>
            <select id="enc" class="field mt-1" bind:value={encoding}>
              <option value="">Upstream default (UTF-8 with BOM)</option>
              <option value="same_as_input">Same as input</option>
              <option value="utf_8">UTF-8</option>
              <option value="utf_8_sig">UTF-8 with BOM</option>
              <option value="latin_1">Latin-1</option>
            </select>
          </div>
        {/if}
      </div>

      {#if tool !== 'shift' && tool !== 'suba'}
        <details class="text-sm">
          <summary class="cursor-pointer text-neutral-600 hover:text-neutral-900 dark:text-neutral-400 dark:hover:text-neutral-100">More options</summary>
          <div class="mt-3 space-y-3">
            <div>
              <label class="label" for="emb">Embedded subtitles as reference</label>
              <select id="emb" class="field mt-1 sm:w-64" bind:value={embedded}>
                <option value="auto">Automatic</option>
                <option value="on">Use if available</option>
                <option value="off">Never</option>
              </select>
            </div>
            {#if tool === 'lapse'}
              <label class="flex items-start gap-2">
                <input class="mt-1" type="checkbox" bind:checked={whisper} />
                <span>Use Whisper to ignore music and noise <span class="text-neutral-500">(slower, several minutes per film)</span></span>
              </label>
            {/if}
          </div>
        </details>
      {/if}

      {#if error}<p class="text-sm text-red-600 dark:text-red-400">{error}</p>{/if}

      <div class="flex flex-col gap-3 border-t border-neutral-200 pt-4 sm:flex-row sm:items-center dark:border-neutral-800">
        <p class="flex-1 text-xs text-neutral-500">
          Saved next to the video. The subtitle it replaces is kept as <span class="font-mono">.bak</span> and can be restored from the job list.
        </p>
        <button class="btn-primary sm:w-40" disabled={!canSubmit} onclick={submit}>
          {busy ? 'Queuing…' : tool === 'shift' ? 'Shift subtitle' : 'Sync subtitle'}
        </button>
      </div>
    </div>
  {/if}
</section>
