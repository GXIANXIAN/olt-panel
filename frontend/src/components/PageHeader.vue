<script setup lang="ts">
import { Refresh } from '@element-plus/icons-vue'

import FreshnessBadge from '@/components/FreshnessBadge.vue'
import type { FreshnessMeta } from '@/api/types'

withDefaults(
  defineProps<{
    title: string
    subtitle?: string
    meta?: FreshnessMeta | null
    refreshing?: boolean
  }>(),
  { subtitle: '', meta: null, refreshing: false },
)

defineEmits<{
  refresh: []
}>()
</script>

<template>
  <header class="page-head">
    <div class="page-head__copy">
      <h1>{{ title }}</h1>
      <p v-if="subtitle">{{ subtitle }}</p>
    </div>
    <div class="page-head__tools">
      <FreshnessBadge :meta="meta" />
      <button
        class="btn btn--line btn--icon"
        type="button"
        :disabled="refreshing"
        aria-label="立即刷新"
        title="立即刷新"
        @click="$emit('refresh')"
      >
        <Refresh :class="{ spin: refreshing }" />
      </button>
    </div>
  </header>
</template>

<style scoped>
.page-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 22px;
}

.page-head__copy {
  min-width: 0;
}

h1 {
  margin: 0;
  font-family: var(--font-display);
  font-size: clamp(27px, 2.6vw, 36px);
  font-weight: 700;
  line-height: 1.12;
  letter-spacing: 0.01em;
  color: var(--text);
}

p {
  margin: 7px 0 0;
  color: var(--muted);
  font-size: 13px;
}

.page-head__tools {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: 0 0 auto;
  padding-bottom: 3px;
}

@media (max-width: 680px) {
  .page-head {
    align-items: flex-start;
    flex-direction: column;
    gap: 12px;
    margin-bottom: 18px;
  }
  .page-head__tools {
    width: 100%;
    justify-content: space-between;
    padding-bottom: 0;
  }
}
</style>
