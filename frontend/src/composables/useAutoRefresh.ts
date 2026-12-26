import { onMounted, onUnmounted } from 'vue'

export function useAutoRefresh(callback: () => Promise<void> | void, intervalMs = 15000) {
  let timer: number | undefined

  const run = async () => {
    if (document.visibilityState === 'hidden') return
    await callback()
  }

  const onVisibilityChange = () => {
    if (document.visibilityState === 'visible') {
      void callback()
    }
  }

  onMounted(() => {
    timer = window.setInterval(() => void run(), intervalMs)
    document.addEventListener('visibilitychange', onVisibilityChange)
  })

  onUnmounted(() => {
    if (timer !== undefined) window.clearInterval(timer)
    document.removeEventListener('visibilitychange', onVisibilityChange)
  })
}
