<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink } from 'vue-router'

import StatusPill from '@/components/StatusPill.vue'
import { portStatusMeta } from '@/lib/status'
import type { Port } from '@/api/types'

const props = defineProps<{
  port: Port
}>()

const meta = computed(() => portStatusMeta(props.port.oper_status))
const paddedPort = computed(() => String(props.port.port_no).padStart(2, '0'))
</script>

<template>
  <RouterLink
    class="pon-lane"
    :class="[`pon-lane--${meta.tone}`, { 'pon-lane--down': port.oper_status === 'down' }]"
    :to="{ name: 'onus', query: { slot: port.board_slot, port: port.port_no } }"
    :aria-label="`PON ${port.name}，${meta.label}，${port.onu_online_count}/${port.onu_total_count} 台 ONU 在线，查看 ONU`"
  >
    <span class="pon-lane__top">
      <span class="pon-lane__ident">
        <span class="pon-lane__kind">PON</span>
        <span class="pon-lane__num">{{ paddedPort }}</span>
      </span>
      <StatusPill :tone="meta.tone" :label="meta.label" />
    </span>
    <span class="pon-lane__path">0/{{ port.board_slot }}/{{ port.port_no }}</span>
    <span class="pon-lane__counts">
      <strong>{{ port.onu_online_count }}</strong>
      <span>/ {{ port.onu_total_count }} 台 ONU 在线</span>
    </span>
    <span class="pon-lane__dots" aria-hidden="true">
      <template v-if="port.onu_total_count > 0">
        <i
          v-for="index in port.onu_total_count"
          :key="index"
          class="pon-lane__dot"
          :class="{ 'is-on': index <= port.onu_online_count }"
        ></i>
      </template>
      <span v-else class="pon-lane__nodots">无 ONU</span>
    </span>
  </RouterLink>
</template>

<style scoped>
.pon-lane {
  --lane-accent: var(--aqua);
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-height: 148px;
  padding: 14px 14px 12px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-left: 2px solid var(--lane-accent);
  border-radius: var(--radius-sm);
}

.pon-lane:hover {
  border-color: var(--line-strong);
  border-left-color: var(--aqua);
  background: #ffffff;
}

.pon-lane--bad {
  --lane-accent: var(--coral);
  background: #fcf7f4;
}

.pon-lane--warn {
  --lane-accent: var(--amber);
}

.pon-lane--muted {
  --lane-accent: var(--muted-2);
}

.pon-lane__top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.pon-lane__ident {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  line-height: 1;
}

.pon-lane__kind {
  color: var(--muted);
  font-family: var(--font-display);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.13em;
}

.pon-lane__num {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 30px;
  font-weight: 600;
  letter-spacing: 0.01em;
}

.pon-lane__path {
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 11.5px;
}

.pon-lane__counts {
  display: flex;
  align-items: baseline;
  gap: 4px;
  margin-top: 6px;
  color: var(--muted);
  font-size: 12px;
}

.pon-lane__counts strong {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 600;
  line-height: 1;
}

.pon-lane__dots {
  display: flex;
  align-items: center;
  gap: 4px;
  min-height: 10px;
  margin-top: auto;
  padding-top: 6px;
}

.pon-lane__dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--line-strong);
}

.pon-lane__dot.is-on {
  background: var(--aqua);
}

.pon-lane--down .pon-lane__dot {
  background: var(--line-strong);
}

.pon-lane__nodots {
  color: var(--muted-2);
  font-size: 11px;
}
</style>
