<script lang="ts">
  // A handful of 16px stroke icons, drawn for this app.
  const paths = {
    folder: 'M2 4.5A1.5 1.5 0 0 1 3.5 3h3l1.5 1.5h4.5A1.5 1.5 0 0 1 14 6v5.5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 2 11.5z',
    film: 'M3 2.5h10a.5.5 0 0 1 .5.5v10a.5.5 0 0 1-.5.5H3a.5.5 0 0 1-.5-.5V3a.5.5 0 0 1 .5-.5zM5 2.5v11M11 2.5v11M2.5 5.5H5M2.5 8h2.5M2.5 10.5H5M11 5.5h2.5M11 8h2.5M11 10.5h2.5',
    play: 'M5 3.5v9l7-4.5z',
    pause: 'M4.5 3.5h2.5v9H4.5zM9 3.5h2.5v9H9z',
    close: 'M4 4l8 8M12 4l-8 8',
    up: 'M8 13V3.5M4 7l4-4 4 4',
    search: 'M7 12A5 5 0 1 0 7 2a5 5 0 0 0 0 10zM10.5 10.5 14 14',
    upload: 'M8 10.5V2.5M5 5.5l3-3 3 3M3 10v2.5a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V10',
    lines: 'M3 11h10M3 8h6M3 5h8',
  } as const

  let { name, class: cls = '' }: { name: keyof typeof paths; class?: string } = $props()
</script>

<svg
  class="size-4 shrink-0 {cls}"
  viewBox="0 0 16 16"
  fill="none"
  stroke="currentColor"
  stroke-width="1.4"
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden="true"
>
  <path d={paths[name]} fill={name === 'play' || name === 'pause' ? 'currentColor' : 'none'} />
</svg>
