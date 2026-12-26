<script setup lang="ts">
import { computed } from 'vue'

import { boardStatusMeta, workModeLabel, type Tone } from '@/lib/status'
import type { Board } from '@/api/types'

const props = withDefaults(
  defineProps<{
    boards: Board[]
    selectedSlot?: number | null
    dense?: boolean
  }>(),
  { selectedSlot: null, dense: false },
)

defineEmits<{
  select: [slot: number]
}>()

const slots = computed(() => {
  const maxSlot = Math.max(5, ...props.boards.map((board) => board.slot))
  return Array.from({ length: maxSlot + 1 }, (_, index) => {
    const board = props.boards.find((item) => item.slot === index) ?? null
    const present = Boolean(board?.board_type)
    const status = present ? board?.status ?? 'unknown' : 'empty'
    const meta = boardStatusMeta(status)
    let led: Tone | 'active' = meta.tone
    if (present && status === 'normal' && board?.work_mode === 'active') led = 'active'
    return {
      slot: index,
      board,
      present,
      status,
      meta,
      led,
      mode: present ? workModeLabel(board?.work_mode) : '未安装',
    }
  })
})

function slotLabel(item: (typeof slots.value)[number]) {
  if (!item.present) return `槽位 ${item.slot}，空槽`
  return `槽位 ${item.slot}，${item.board?.board_type ?? '单板'}，${item.meta.label}`
}
</script>

<template>
  <div class="chassis" :class="{ 'chassis--dense': dense }" role="group" aria-label="机框槽位">
    <button
      v-for="item in slots"
      :key="item.slot"
      type="button"
      class="slot"
      :class="[
        `slot--${item.led}`,
        { 'slot--empty': !item.present, 'slot--selected': selectedSlot === item.slot },
      ]"
      :aria-label="slotLabel(item)"
      :aria-pressed="selectedSlot === item.slot"
      :title="`${item.board?.board_desc ?? item.mode}`"
      @click="$emit('select', item.slot)"
    >
      <span class="slot__top">
        <span class="slot__index">
          <span class="slot__index-label">槽位</span>
          <span class="slot__index-num">{{ String(item.slot).padStart(2, '0') }}</span>
        </span>
        <i class="slot__led" aria-hidden="true"></i>
      </span>
      <span class="slot__type">{{ item.present ? item.board?.board_type : '空槽' }}</span>
      <span class="slot__foot">
        <span class="slot__mode">{{ item.mode }}</span>
        <span class="slot__status">{{ item.present ? item.meta.label : '—' }}</span>
      </span>
    </button>
  </div>
</template>

<style scoped>
.chassis {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 8px;
  padding: 9px;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 7px;
  background:
    linear-gradient(180deg, rgba(255, 255, 255, 0.045), rgba(0, 0, 0, 0.1)),
    rgba(5, 24, 29, 0.26);
}

.chassis--dense {
  gap: 6px;
  padding: 7px;
}

.slot {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 5px;
  min-height: 132px;
  padding: 11px 9px 9px;
  overflow: hidden;
  color: #eef5ef;
  text-align: left;
  background: rgba(255, 255, 255, 0.055);
  border: 1px solid rgba(255, 255, 255, 0.13);
  border-radius: 3px;
  cursor: pointer;
}

.chassis--dense .slot {
  min-height: 112px;
  padding: 10px 9px 8px;
}

.slot::after {
  content: '';
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  width: 2px;
  background: transparent;
}

.slot--ok::after,
.slot--active::after {
  background: var(--aqua-bright);
}

.slot--bad::after {
  background: var(--coral);
}

.slot--warn::after {
  background: var(--amber);
}

.slot:hover {
  border-color: rgba(240, 163, 46, 0.65);
  background: rgba(255, 255, 255, 0.09);
}

.slot--selected {
  border-color: var(--amber);
  background: rgba(240, 163, 46, 0.12);
  box-shadow: inset 0 0 0 1px rgba(240, 163, 46, 0.28);
}

.slot__top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 4px;
}

.slot__index {
  display: flex;
  flex-direction: column;
  line-height: 1;
}

.slot__index-label {
  margin-bottom: 4px;
  color: rgba(235, 245, 239, 0.48);
  font-size: 10px;
  letter-spacing: 0.08em;
}

.slot__index-num {
  font-family: var(--font-display);
  font-size: 25px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: rgba(242, 248, 243, 0.95);
}

.slot__led {
  display: block;
  width: 7px;
  height: 7px;
  margin-top: 2px;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.3);
}

.slot--ok .slot__led {
  background: var(--aqua-bright);
  box-shadow: 0 0 0 3px rgba(122, 223, 209, 0.13);
}

.slot--active .slot__led {
  background: var(--amber);
  box-shadow: 0 0 0 3px rgba(240, 163, 46, 0.17);
  animation: led-breathe 2.8s ease-in-out infinite;
}

.slot--bad .slot__led {
  background: #ef725d;
  box-shadow: 0 0 0 3px rgba(239, 114, 93, 0.15);
}

.slot--warn .slot__led {
  background: var(--amber);
}

.slot--empty .slot__led {
  background: rgba(255, 255, 255, 0.22);
}

@keyframes led-breathe {
  50% {
    opacity: 0.55;
  }
}

.slot__type {
  margin-top: auto;
  color: #f1f6f1;
  font-family: var(--font-display);
  font-size: 13px;
  font-weight: 600;
  line-height: 1.22;
  overflow-wrap: anywhere;
}

.slot--empty .slot__type {
  color: rgba(235, 245, 239, 0.42);
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 500;
}

.slot__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  color: rgba(235, 245, 239, 0.5);
  font-size: 10.5px;
  line-height: 1.25;
}

.slot__mode {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.slot__status {
  flex: 0 0 auto;
}

.slot--bad .slot__status {
  color: #ff9c8a;
}

.slot--ok .slot__status {
  color: #a9e7dd;
}

.slot--active .slot__status {
  color: #f5c16c;
}

@media (max-width: 1100px) {
  .chassis {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
  .slot {
    min-height: 112px;
  }
}

@media (max-width: 520px) {
  .chassis {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
