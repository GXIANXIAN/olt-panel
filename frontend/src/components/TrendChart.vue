<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { DataLine } from '@element-plus/icons-vue'
import { LineChart } from 'echarts/charts'
import {
  AxisPointerComponent,
  GridComponent,
  LegendComponent,
  TooltipComponent,
} from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import type { EChartsOption, EChartsType } from 'echarts'

echarts.use([
  LineChart,
  AxisPointerComponent,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  CanvasRenderer,
])

const props = withDefaults(
  defineProps<{
    option: EChartsOption | null
    hasData: boolean
    ariaLabel?: string
    emptyTitle?: string
    emptyHint?: string
    height?: string
  }>(),
  {
    ariaLabel: '趋势图',
    emptyTitle: '当前时段没有采样数据',
    emptyHint: '可切换时间范围，或稍后刷新再试。',
    height: '280px',
  },
)

const chartEl = ref<HTMLDivElement | null>(null)
let chart: EChartsType | null = null
let observer: ResizeObserver | null = null
let resizeFrame = 0

function renderChart() {
  if (!chart) return
  if (!props.hasData || !props.option) {
    chart.clear()
    return
  }
  chart.setOption(props.option, true)
}

function scheduleResize() {
  if (resizeFrame) return
  resizeFrame = window.requestAnimationFrame(() => {
    resizeFrame = 0
    chart?.resize()
  })
}

onMounted(() => {
  const element = chartEl.value
  if (!element) return
  const existing = echarts.getInstanceByDom(element)
  if (existing) existing.dispose()
  chart = echarts.init(element, undefined, { renderer: 'canvas' })
  renderChart()
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(() => scheduleResize())
    observer.observe(element)
  }
  window.addEventListener('resize', scheduleResize, { passive: true })
})

watch(
  () => [props.hasData, props.option] as const,
  () => renderChart(),
  { flush: 'post' },
)

onBeforeUnmount(() => {
  window.removeEventListener('resize', scheduleResize)
  observer?.disconnect()
  observer = null
  if (resizeFrame) {
    window.cancelAnimationFrame(resizeFrame)
    resizeFrame = 0
  }
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div class="trend-chart" :style="{ height }">
    <div
      ref="chartEl"
      class="trend-chart__canvas"
      :class="{ 'trend-chart__canvas--empty': !hasData }"
      :role="hasData ? 'img' : undefined"
      :aria-label="hasData ? ariaLabel : undefined"
      :aria-hidden="hasData ? undefined : 'true'"
    ></div>

    <div v-if="!hasData" class="trend-empty">
      <span class="trend-empty__mark" aria-hidden="true"><DataLine /></span>
      <strong>{{ emptyTitle }}</strong>
      <p>{{ emptyHint }}</p>
    </div>
  </div>
</template>

<style scoped>
.trend-chart {
  position: relative;
  width: 100%;
  min-width: 0;
}

.trend-chart__canvas {
  width: 100%;
  height: 100%;
}

.trend-chart__canvas--empty {
  visibility: hidden;
  pointer-events: none;
}

.trend-empty {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 18px 22px;
  text-align: center;
  background:
    repeating-linear-gradient(0deg, rgba(17, 42, 47, 0.018) 0 1px, transparent 1px 22px),
    linear-gradient(180deg, #f8faf7, #f1f5f1);
  border: 1px dashed var(--line);
  border-radius: 4px;
}

.trend-empty__mark {
  display: grid;
  place-items: center;
  width: 36px;
  height: 36px;
  margin-bottom: 5px;
  color: var(--muted);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 50%;
}

.trend-empty__mark svg {
  width: 16px;
  height: 16px;
}

.trend-empty strong {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 15px;
  font-weight: 600;
  line-height: 1.35;
}

.trend-empty p {
  max-width: 36em;
  margin: 0;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.65;
}

@media (max-width: 560px) {
  .trend-empty {
    padding: 14px 16px;
  }
  .trend-empty strong {
    font-size: 14px;
  }
}
</style>
