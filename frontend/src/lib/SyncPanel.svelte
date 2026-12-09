<script lang="ts">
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
      if (encoding) options.encoding = encoding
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

  const label = 'block text-xs font-medium uppercase tracking-wide text-slate-500'
  const field =
    'w-full rounded-lg border border-slate-300 bg-transparent px-3 py-2 text-sm outline-none focus:border-accent dark:border-slate-700 dark:bg-slate-900'
</script>

<section class="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
  {#if !video}
    <p class="py-10 text-center text-sm text-slate-400">Pick a video from your library to sync its subtitles.</p>
  {:else}
    <div class="flex items-start gap-3">
      <div class="min-w-0 flex-1">
        <h2 class="truncate text-lg font-semibold" title={video.name}>{video.name}</h2>
        <p class="text-xs text-slate-400">{formatSize(video.size)}</p>
      </div>
      <button
        class="shrink-0 rounded-md border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 dark:border-slate-700 dark:hover:bg-slate-800"
        onclick={preview}
      >
        ▶ Preview
      </button>
    </div>

    <div class="mt-5 space-y-5">
      <div>
        <span class={label}>Subtitle to fix</span>
        <div class="mt-2 inline-flex rounded-lg border border-slate-300 p-0.5 text-sm dark:border-slate-700">
          <button
            class="rounded-md px-3 py-1 {source === 'library' ? 'bg-accent text-white' : ''} disabled:opacity-40"
            disabled={!video.subtitles.length}
            onclick={() => (source = 'library')}
          >
            Next to the video
          </button>
          <button class="rounded-md px-3 py-1 {source === 'upload' ? 'bg-accent text-white' : ''}" onclick={() => (source = 'upload')}>
            Upload a file
          </button>
        </div>

        {#if source === 'library'}
          <ul class="mt-3 space-y-1.5">
            {#each video.subtitles as sub (sub.path)}
              <li>
                <label class="flex items-center gap-3 rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-800 {chosen?.path === sub.path ? 'border-accent bg-indigo-50/60 dark:bg-indigo-950/30' : ''}">
                  <input type="radio" name="sub" checked={chosen?.path === sub.path} onchange={() => (chosen = sub)} />
                  <span class="min-w-0 flex-1 truncate">{sub.name}</span>
                  {#if sub.lang}<span class="rounded bg-slate-100 px-1.5 text-xs dark:bg-slate-800">{sub.lang}</span>{/if}
                  {#each sub.flags as flag}<span class="rounded bg-amber-100 px-1.5 text-xs text-amber-800 dark:bg-amber-950 dark:text-amber-300">{flag}</span>{/each}
                </label>
              </li>
            {/each}
          </ul>
        {:else}
          <label
            class="mt-3 flex cursor-pointer flex-col items-center rounded-lg border-2 border-dashed px-4 py-6 text-sm text-slate-500 {dragging ? 'border-accent bg-indigo-50/60 dark:bg-indigo-950/30' : 'border-slate-300 dark:border-slate-700'}"
            ondragover={(e) => { e.preventDefault(); dragging = true }}
            ondragleave={() => (dragging = false)}
            ondrop={(e) => { e.preventDefault(); dragging = false; pick(e.dataTransfer?.files[0]) }}
          >
            <input class="hidden" type="file" accept=".srt,.ass,.ssa,.vtt,.sub,.sbv,.smi" onchange={(e) => pick(e.currentTarget.files?.[0])} />
            {#if file}<strong class="text-slate-800 dark:text-slate-200">{file.name}</strong>{:else}Drop a subtitle here, or click to choose{/if}
          </label>
        {/if}

        {#if needsLang && hasSubtitle}
          <div class="mt-3 flex items-end gap-3">
            <div class="w-40">
              <label class={label} for="lang">Language code</label>
              <input id="lang" class="{field} mt-1" placeholder="en, swe, pt-BR" bind:value={lang} disabled={untagged} />
            </div>
            <label class="flex items-center gap-2 pb-2 text-sm"><input type="checkbox" bind:checked={untagged} /> No language tag</label>
          </div>
          <p class="mt-1 text-xs text-slate-400">Used in the result's filename, e.g. <span class="font-mono">{video.name.replace(/\.[^.]+$/, '')}.{untagged ? '' : lang || 'xx'}.srt</span></p>
        {/if}
      </div>

      <div class="grid gap-4 sm:grid-cols-2">
        <div>
          <label class={label} for="tool">Method</label>
          <select id="tool" class="{field} mt-1" bind:value={tool}>
            {#each TOOLS as t}<option value={t.id}>{t.label}</option>{/each}
          </select>
          <p class="mt-1 text-xs text-slate-400">{toolInfo?.hint}</p>
        </div>
        {#if tool === 'shift'}
          <div>
            <label class={label} for="shift">Shift (ms)</label>
            <input id="shift" type="number" step="100" class="{field} mt-1" bind:value={shiftMs} />
            <p class="mt-1 text-xs text-slate-400">Negative = earlier, positive = later.</p>
          </div>
        {:else}
          <div>
            <label class={label} for="enc">Output encoding</label>
            <select id="enc" class="{field} mt-1" bind:value={encoding}>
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
          <summary class="cursor-pointer text-slate-500">More options</summary>
          <div class="mt-3 space-y-3">
            <div>
              <label class={label} for="emb">Embedded subtitles as reference</label>
              <select id="emb" class="{field} mt-1 sm:w-64" bind:value={embedded}>
                <option value="auto">Automatic</option>
                <option value="on">Use if available</option>
                <option value="off">Never</option>
              </select>
            </div>
            {#if tool === 'lapse'}
              <label class="flex items-start gap-2">
                <input class="mt-1" type="checkbox" bind:checked={whisper} />
                <span>Use Whisper to ignore music and noise <span class="text-slate-400">(slower, several minutes per film)</span></span>
              </label>
            {/if}
          </div>
        </details>
      {/if}

      <p class="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-500 dark:bg-slate-800/50">
        The result is saved next to the video. The subtitle it replaces is kept as <span class="font-mono">.bak</span>, and you can restore it from the job list.
      </p>

      {#if error}<p class="text-sm text-red-600 dark:text-red-400">{error}</p>{/if}

      <button class="w-full rounded-lg bg-accent px-4 py-2.5 text-sm font-medium text-white disabled:opacity-40" disabled={!canSubmit} onclick={submit}>
        {busy ? 'Queuing…' : tool === 'shift' ? 'Shift subtitle' : 'Sync subtitle'}
      </button>
    </div>
  {/if}
</section>
