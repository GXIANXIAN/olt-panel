<script setup lang="ts">
import type { Tone } from '@/lib/status'

defineProps<{
  tone: Tone
  label: string
}>()
</script>

<template>
  <span class="pill" :class="`pill--${tone}`">
    <i class="pill__dot" aria-hidden="true"></i>
    <span>{{ label }}</span>
  </span>
</template>

<style scoped>
.pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 22px;
  padding: 2px 8px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
  letter-spacing: 0.01em;
}

.pill__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
  flex: 0 0 auto;
}

.pill--ok {
  color: #146f66;
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.18);
}

.pill--bad {
  color: #a43a2a;
  background: var(--coral-soft);
  border-color: rgba(216, 90, 70, 0.2);
}

.pill--warn {
  color: #8b5a0c;
  background: var(--amber-soft);
  border-color: rgba(184, 116, 16, 0.2);
}

.pill--muted {
  color: var(--muted);
  background: #eef2ee;
  border-color: var(--line);
}

.pill--info {
  color: var(--ink-2);
  background: #e7efec;
  border-color: var(--line);
}
</style>
