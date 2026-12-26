<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

import { formatDateTime, formatRelative } from '@/lib/format'
import { deviceHealthMeta, type StatusMeta } from '@/lib/status'
import type { FreshnessMeta } from '@/api/types'

const props = defineProps<{
  meta?: FreshnessMeta | null
}>()

const now = ref(Date.now())
let timer: number | undefined

onMounted(() => {
  timer = window.setInterval(() => {
    now.value = Date.now()
  }, 5000)
})

onUnmounted(() => {
  if (timer !== undefined) window.clearInterval(timer)
})

const health = computed<StatusMeta>(() => {
  if (!props.meta) return { label: '等待同步', tone: 'muted' }
  return deviceHealthMeta(props.meta)
})

const relative = computed(() => formatRelative(props.meta?.last_success_at, now.value))

const tooltip = computed(() => {
  const meta = props.meta
  if (!meta) return ''
  const parts = [
    `最近成功：${formatDateTime(meta.last_success_at)}`,
    `最近轮询：${formatDateTime(meta.last_poll_at)}`,
    `轮询周期：${meta.poll_interval_seconds} 秒`,
  ]
  if (meta.poll_duration_ms !== null) parts.push(`本次耗时：${meta.poll_duration_ms} ms`)
  if (meta.last_error) parts.push(`错误：${meta.last_error}`)
  return parts.join('\n')
})
</script>

<template>
  <span class="fresh" :class="`fresh--${health.tone}`" :title="tooltip">
    <i class="fresh__dot" aria-hidden="true"></i>
    <span class="fresh__label">{{ health.label }}</span>
    <span class="fresh__rule" aria-hidden="true"></span>
    <span class="fresh__time">最后同步 {{ relative }}</span>
  </span>
</template>

<style scoped>
.fresh {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
  color: var(--muted);
  font-size: 12px;
  white-space: nowrap;
}

.fresh__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
  flex: 0 0 auto;
}

.fresh__label {
  color: var(--text);
  font-weight: 600;
}

.fresh__rule {
  width: 1px;
  height: 12px;
  background: var(--line);
}

.fresh__time {
  font-variant-numeric: tabular-nums;
}

.fresh--ok .fresh__dot {
  color: var(--aqua);
  box-shadow: 0 0 0 4px rgba(36, 142, 133, 0.12);
}

.fresh--warn .fresh__dot {
  color: var(--amber-deep);
  box-shadow: 0 0 0 4px rgba(240, 163, 46, 0.16);
}

.fresh--bad .fresh__dot {
  color: var(--coral);
  box-shadow: 0 0 0 4px rgba(216, 90, 70, 0.13);
}

.fresh--muted .fresh__dot {
  color: var(--muted-2);
}

@media (max-width: 560px) {
  .fresh__time {
    display: none;
  }
  .fresh__rule {
    display: none;
  }
}
</style>
