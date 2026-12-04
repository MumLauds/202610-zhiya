<script setup>
defineProps({ name: { type: String, required: true } })

const paths = {
  home: 'm3 10 9-7 9 7v9a2 2 0 0 1-2 2h-4v-6H9v6H5a2 2 0 0 1-2-2z',
  user: 'M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2m12-13a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z',
  users: 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2m11-13a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm9 13v-2a4 4 0 0 0-3-3.9M16 4.1a4 4 0 0 1 0 7.8',
  book: 'M12 7v14m0-14C9 4 5 4 2 5v14c3-1 7-1 10 2 3-3 7-3 10-2V5c-3-1-7-1-10 2Z',
  trend: 'm3 17 6-6 4 4 8-8m-6 0h6v6',
  calendar: 'M8 2v4m8-4v4M3 10h18M5 4h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z',
  spark: 'M12 2 9.8 9.8 2 12l7.8 2.2L12 22l2.2-7.8L22 12l-7.8-2.2L12 2Z',
  star: 'm12 2 3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1z',
  bars: 'M3 21V11h4v10Zm7 0V3h4v18Zm7 0v-7h4v7Z',
  sprout: 'M7 20h10m-5 0v-9m0 3c0-4-3-7-8-7 0 5 3 7 8 7Zm0-2c0-5 3-8 8-8 0 5-3 8-8 8Z',
  chevron: 'm9 18 6-6-6-6',
  down: 'm6 9 6 6 6-6',
  chat: 'M21 15a2 2 0 0 1-2 2H8l-5 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2Zm-13-5h8',
  layers: 'm12 2 10 5-10 5L2 7zM2 12l10 5 10-5M2 17l10 5 10-5',
  play: 'm8 5 12 7-12 7V5Z',
  check: 'm5 12 4 4L19 6',
  checkCircle: 'M22 12a10 10 0 1 0-20 0 10 10 0 0 0 20 0Zm-14 0 3 3 5-6',
  pause: 'M9 5v14m6-14v14',
  arrowDown: 'M12 4v16m-5-5 5 5 5-5',
  plus: 'M12 5v14M5 12h14',
  edit: 'm13.5 6.5 4 4M4 20l1-5L16 4a2.8 2.8 0 0 1 4 4L9 19l-5 1Z',
  upload: 'M12 16V3m-5 5 5-5 5 5M4 16v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4',
  image: 'M3 4h18v16H3zM3 16l5-5 5 5 3-3 5 5M16 8h.01',
  trash: 'M4 6h16m-10 0V3h4v3m-8 0 1 15h10l1-15m-8 3v8m4-8v8',
  switch: 'M3 7h17m-4-4 4 4-4 4m5 6H4m4-4-4 4 4 4',
  heart: 'M20.8 8.6c0-4.4-5.5-6-8.8-2-3.3-4-8.8-2.4-8.8 2 0 4.2 5 7.5 8.8 10.4 3.8-2.9 8.8-6.2 8.8-10.4Z',
  target: 'M12 2a10 10 0 1 0 10 10m-4 0a6 6 0 1 1-6-6m0 6 8-8m-4 0h4v4',
  clock: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Zm0-15v5l3 2',
  info: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Zm0-11v5m0-8h.01',
  shield: 'M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Zm-3-10 2 2 4-4',
  card: 'M3 6h18v12H3zM3 10h18m-14 4h4',
  logout: 'M9 5H4v14h5m0-7h12m-4-4 4 4-4 4',
  reset: 'M3 11a9 9 0 1 1 2 7M3 5v6h6',
  search: 'M21 21l-4.3-4.3M19 11a8 8 0 1 1-16 0 8 8 0 0 1 16 0Z',
  grid: 'M3 3h7v7H3zm11 0h7v7h-7zM3 14h7v7H3zm11 0h7v7h-7z',
  robot: 'M12 2v4M8 13h.01M16 13h.01M2 13h2m16 0h2M7 7h10a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3v-7a3 3 0 0 1 3-3Z',
}
</script>

<template>
  <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.85"
       stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
    <path :d="paths[name]" />
  </svg>
</template>
