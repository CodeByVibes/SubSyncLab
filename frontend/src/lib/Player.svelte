<script lang="ts">
  import Icon from './Icon.svelte'
  import { api, basename, cueHtml, formatClock, type Cue, type Job, type MediaInfo, type Track } from './api'

  let {
    video,
    tracks,
    onclose,
    onsubmitted,
  }: {
    video: string
    tracks: Track[]
    onclose: () => void
    onsubmitted?: (job: Job) => void
  } = $props()

  let el: HTMLVideoElement | undefined = $state()
  let info = $state<MediaInfo | null>(null)
  let mode = $state<'direct' | 'transcode'>('direct')
  let offset = $state(0) // where the current transcode stream starts, in video seconds
  let src = $state('')
  let current = $state(0) // absolute video time
  let playing = $state(false)
  // While the seek slider is dragged it follows the pointer, not playback;
  // otherwise every animation frame would snap the thumb back. Seek on release.
  let scrub = $state<number | null>(null)
  let resume = true // start playing as soon as the next source is ready
  let notice = $state('')
  let error = $state('')

  let trackPath = $state<string | null>(null)
  let cues = $state<Cue[]>([])
  let cueError = $state('')
  let nudgeMs = $state(0)
  let saving = $state(false)
  let saved = $state('')

  const duration = $derived(info?.duration ?? el?.duration ?? 0)
  const track = $derived(tracks.find((t) => t.path === trackPath) ?? null)
  const active = $derived(
    cues.filter((c) => c.start * 1000 + nudgeMs <= current * 1000 && current * 1000 < c.end * 1000 + nudgeMs),
  )

  $effect(() => {
    trackPath = tracks[0]?.path ?? null
  })

  $effect(() => {
    const path = trackPath
    cues = []
    cueError = ''
    nudgeMs = 0
    saved = ''
    if (!path) return
    let stale = false
    api.cues(path).then(
      (c) => !stale && (cues = c),
      (e) => !stale && (cueError = (e as Error).message),
    )
    return () => (stale = true)
  })

  $effect(() => {
    let stale = false
    api.mediaInfo(video).then(
      (i) => {
        if (stale) return
        info = i
        if (i.direct_play) {
          mode = 'direct'
          src = api.videoUrl(video)
        } else {
          notice = 'This file uses codecs browsers can’t play, so it is being converted on the fly.'
          startTranscode(0)
        }
      },
      (e) => !stale && (error = (e as Error).message),
    )
    return () => (stale = true)
  })

  function startTranscode(at: number, autoplay = true) {
    mode = 'transcode'
    offset = at
    current = at
    resume = autoplay
    src = api.transcodeUrl(video, at)
  }

  function seek(to: number) {
    to = Math.min(Math.max(to, 0), duration || to)
    if (mode === 'direct' && el) {
      el.currentTime = to
      current = to
    } else {
      startTranscode(to, playing)
    }
  }

  function onVideoError() {
    if (mode === 'direct' && info) {
      notice = 'The browser couldn’t play this file directly, so it is being converted on the fly.'
      startTranscode(current, true)
    } else {
      error = 'Playback failed. Check that ffmpeg can read this file.'
    }
  }

  // Smooth subtitle timing while playing (timeupdate alone only fires ~4x a second).
  $effect(() => {
    if (!playing) return
    let frame = requestAnimationFrame(function tick() {
      if (el) current = offset + el.currentTime
      frame = requestAnimationFrame(tick)
    })
    return () => cancelAnimationFrame(frame)
  })

  function toggle() {
    if (!el) return
    if (el.paused) el.play().catch(() => {})
    else el.pause()
  }

  function jumpCue(direction: 1 | -1) {
    const now = current * 1000
    const times = cues.map((c) => c.start * 1000 + nudgeMs)
    const target =
      direction === 1 ? times.find((t) => t > now + 50) : [...times].reverse().find((t) => t < now - 600)
    if (target != null) seek(Math.max(target - 300, 0) / 1000)
  }

  function nudge(ms: number) {
    nudgeMs += ms
    saved = ''
  }

  async function saveShift() {
    if (!track || !nudgeMs) return
    saving = true
    error = ''
    try {
      const job = await api.createJob({
        video_path: video,
        subtitle_path: track.path,
        tool: 'shift',
        options: { shift_ms: nudgeMs },
      })
      onsubmitted?.(job)
      saved = `Queued: shift ${nudgeMs > 0 ? '+' : ''}${nudgeMs} ms`
    } catch (e) {
      error = (e as Error).message
    } finally {
      saving = false
    }
  }

  function onKey(e: KeyboardEvent) {
    const t = e.target as HTMLElement
    // The seek slider is an <input> too, but it should not swallow the shortcuts.
    const typing = t.tagName === 'INPUT' && (t as HTMLInputElement).type !== 'range'
    if (t.tagName === 'SELECT' || typing || (t.tagName === 'BUTTON' && e.key === ' ')) return
    if (e.key === 'Escape') onclose()
    else if (e.key === ' ') (e.preventDefault(), toggle())
    else if (e.key === 'ArrowLeft') (e.preventDefault(), seek(current - 5))
    else if (e.key === 'ArrowRight') (e.preventDefault(), seek(current + 5))
    else if (e.key === 'ArrowUp') (e.preventDefault(), jumpCue(-1))
    else if (e.key === 'ArrowDown') (e.preventDefault(), jumpCue(1))
    else if (e.key === 'f') el?.parentElement?.requestFullscreen?.()
  }

  const btn = 'rounded-md border border-neutral-600 px-2.5 py-1 text-xs text-neutral-200 hover:bg-neutral-800 disabled:opacity-40'
  const iconBtn = 'inline-flex size-7 items-center justify-center rounded-md border border-neutral-600 text-neutral-200 hover:bg-neutral-800'
</script>

<svelte:window onkeydown={onKey} />

<!-- Buttons must not keep focus after a click, or Space would press them again instead of pausing. -->
<div
  class="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-3 sm:p-6"
  role="dialog"
  aria-modal="true"
  aria-label="Subtitle preview"
  tabindex="-1"
  onmousedown={(e) => (e.target as HTMLElement).closest('button') && e.preventDefault()}
  {@attach (node) => node.focus()}
>
  <div class="flex max-h-full w-full max-w-5xl flex-col overflow-hidden rounded-lg border border-neutral-800 bg-neutral-950 text-neutral-200 shadow-2xl">
    <div class="flex items-center gap-3 border-b border-neutral-800 px-4 py-2.5">
      <p class="min-w-0 flex-1 truncate text-sm font-medium" title={video}>{basename(video)}</p>
      <button class={iconBtn} onclick={onclose} aria-label="Close preview" title="Close (Esc)"><Icon name="close" /></button>
    </div>

    <div class="relative aspect-video w-full bg-black">
      {#if src}
        <!-- svelte-ignore a11y_media_has_caption -->
        <video
          bind:this={el}
          {src}
          class="h-full w-full"
          oncanplay={() => {
            if (resume) el?.play().catch(() => {})
            resume = false
          }}
          onclick={toggle}
          onplay={() => (playing = true)}
          onpause={() => (playing = false)}
          onended={() => (playing = false)}
          onseeked={() => el && (current = offset + el.currentTime)}
          onerror={onVideoError}
        ></video>
      {/if}
      {#if active.length}
        <div class="pointer-events-none absolute inset-x-0 bottom-[6%] flex flex-col items-center px-8 text-center">
          {#each active as cue (cue.start)}
            <p class="max-w-[90%] rounded bg-black/65 px-3 py-1 text-[clamp(14px,2.4vw,26px)] leading-snug text-white [text-shadow:0_1px_2px_#000]">{@html cueHtml(cue.text)}</p>
          {/each}
        </div>
      {/if}
      {#if error}
        <p class="absolute inset-0 flex items-center justify-center p-6 text-center text-sm text-red-300">{error}</p>
      {/if}
    </div>

    <div class="space-y-3 px-4 py-3">
      <div class="flex items-center gap-3">
        <button class={iconBtn} onclick={toggle} aria-label={playing ? 'Pause' : 'Play'} title="{playing ? 'Pause' : 'Play'} (Space)"><Icon name={playing ? 'pause' : 'play'} /></button>
        <span class="w-24 shrink-0 font-mono text-xs tabular-nums">{formatClock(scrub ?? current)} / {formatClock(duration)}</span>
        <input
          type="range" min="0" max={duration || 1} step="0.1" value={scrub ?? current}
          class="h-1.5 flex-1 cursor-pointer accent-accent"
          aria-label="Seek"
          oninput={(e) => (scrub = Number((e.currentTarget as HTMLInputElement).value))}
          onchange={(e) => {
            seek(Number((e.currentTarget as HTMLInputElement).value))
            scrub = null
            e.currentTarget.blur() // hand the keyboard back to the player shortcuts
          }}
        />
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <button class={btn} onclick={() => jumpCue(-1)} disabled={!cues.length} title="Previous line (↑)">‹ Line</button>
        <button class={btn} onclick={() => jumpCue(1)} disabled={!cues.length} title="Next line (↓)">Line ›</button>
        <span class="mx-1 text-xs text-neutral-500">Jump to</span>
        {#each [10, 30, 50, 70, 90] as pct}
          <button class={btn} disabled={!duration} onclick={() => seek((duration * pct) / 100)}>{pct}%</button>
        {/each}

        <select class="ml-auto rounded-md border border-neutral-600 bg-neutral-900 px-2 py-1 text-xs" bind:value={trackPath} aria-label="Subtitle">
          {#each tracks as t}<option value={t.path}>{t.label}</option>{/each}
          <option value={null}>No subtitles</option>
        </select>
      </div>

      {#if track}
        <div class="flex flex-wrap items-center gap-2 rounded-lg bg-neutral-900 px-3 py-2">
          <span class="text-xs text-neutral-400">Timing</span>
          {#each [-1000, -100, 100, 1000] as step}
            <button class={btn} onclick={() => nudge(step)}>{step > 0 ? '+' : '−'}{Math.abs(step) >= 1000 ? `${Math.abs(step) / 1000} s` : `${Math.abs(step)} ms`}</button>
          {/each}
          <span class="w-20 font-mono text-xs tabular-nums {nudgeMs ? 'text-amber-300' : 'text-neutral-500'}">{nudgeMs > 0 ? '+' : ''}{nudgeMs} ms</span>
          <button class={btn} disabled={!nudgeMs} onclick={() => (nudgeMs = 0)}>Reset</button>
          {#if track.editable}
            <button class="ml-auto rounded-md bg-accent px-3 py-1 text-xs font-medium text-neutral-950 disabled:opacity-40" disabled={!nudgeMs || saving} onclick={saveShift}>
              {saving ? 'Queuing…' : 'Save as shift'}
            </button>
          {/if}
        </div>
      {/if}
      {#if cueError}<p class="text-xs text-red-300">{cueError}</p>{/if}
      {#if saved}<p class="text-xs text-emerald-300">{saved}. It appears in the job list.</p>{/if}
      {#if notice}<p class="text-xs text-neutral-400">{notice}</p>{/if}
      <p class="text-[11px] text-neutral-500">Space play/pause · ← → ±5 s · ↑ ↓ previous/next line · F fullscreen · Esc close</p>
    </div>
  </div>
</div>
