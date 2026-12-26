<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowRight, Bell, WarningFilled } from '@element-plus/icons-vue'

import { ApiError, apiRequest, errorText } from '@/api/http'
import { formatDateTime } from '@/lib/format'
import { useAuthStore } from '@/stores/auth'

interface NotificationItem {
  id: number
  category: string
  title: string
  message: string
  link: string | null
  created_at: string
  read_at: string | null
  read_by: string | null
}

interface NotificationListResponse {
  items: NotificationItem[]
  unread: number
}

const emit = defineEmits<{
  'unread-change': [unread: number]
  'busy-change': [busy: boolean]
}>()

const router = useRouter()
const auth = useAuthStore()

const notifications = ref<NotificationItem[]>([])
const unread = ref(0)
const loading = ref(true)
const refreshing = ref(false)
const initialized = ref(false)
const loaded = ref(false)
const error = ref('')
const actionError = ref('')
const markingId = ref<number | null>(null)
const markingAll = ref(false)

let loadToken = 0

const busy = computed(() => loading.value || refreshing.value)
const hasPendingAction = computed(() => markingId.value !== null || markingAll.value)

watch(
  busy,
  (value) => emit('busy-change', value),
  { immediate: true },
)

function categoryMeta(category: string): { label: string; tone: string } {
  switch (category) {
    case 'report':
      return { label: '报表', tone: 'report' }
    case 'backup':
      return { label: '备份', tone: 'backup' }
    case 'alert':
      return { label: '告警', tone: 'alert' }
    case 'system':
      return { label: '系统', tone: 'system' }
    default:
      return { label: category || '站内通知', tone: 'default' }
  }
}

async function handleUnauthorized(err: unknown): Promise<boolean> {
  if (err instanceof ApiError && err.status === 401) {
    auth.clear()
    await router.replace({ name: 'login' })
    return true
  }
  return false
}

function actionFailure(prefix: string, err: unknown): string {
  if (err instanceof ApiError && err.status === 403) {
    return `${prefix}：无权执行此操作（${errorText(err)}）`
  }
  return `${prefix}：${errorText(err)}`
}

async function load(silent = false) {
  if (hasPendingAction.value) return
  const token = ++loadToken
  if (silent || initialized.value) refreshing.value = true
  else loading.value = true

  try {
    const data = await apiRequest<NotificationListResponse>('/notifications?limit=50')
    if (token !== loadToken) return
    notifications.value = data.items
    unread.value = data.unread
    loaded.value = true
    error.value = ''
    emit('unread-change', data.unread)
  } catch (err) {
    if (token !== loadToken) return
    if (await handleUnauthorized(err)) return
    error.value = errorText(err)
  } finally {
    if (token === loadToken) {
      loading.value = false
      refreshing.value = false
      initialized.value = true
    }
  }
}

async function refresh(silent = false): Promise<void> {
  if (busy.value || hasPendingAction.value) return
  await load(silent)
}

async function markRead(item: NotificationItem) {
  if (item.read_at || busy.value || hasPendingAction.value) return
  actionError.value = ''
  markingId.value = item.id
  try {
    const updated = await apiRequest<NotificationItem>(`/notifications/${item.id}/read`, {
      method: 'POST',
    })
    const index = notifications.value.findIndex((row) => row.id === item.id)
    const wasUnread = !item.read_at
    if (index >= 0) notifications.value.splice(index, 1, updated)
    if (wasUnread) unread.value = Math.max(0, unread.value - 1)
    emit('unread-change', unread.value)
    ElMessage.success('已标为已读')
  } catch (err) {
    if (await handleUnauthorized(err)) return
    actionError.value = actionFailure('标记已读失败', err)
    ElMessage.error(actionError.value)
  } finally {
    markingId.value = null
  }
}

async function markAllRead() {
  if (unread.value === 0 || busy.value || hasPendingAction.value) return
  actionError.value = ''
  markingAll.value = true
  try {
    await apiRequest<{ ok: boolean }>('/notifications/read-all', { method: 'POST' })
    const stamp = new Date().toISOString()
    const username = auth.user?.username ?? null
    notifications.value = notifications.value.map((item) =>
      item.read_at ? item : { ...item, read_at: stamp, read_by: username },
    )
    unread.value = 0
    emit('unread-change', 0)
    ElMessage.success('全部通知已标为已读')
  } catch (err) {
    if (await handleUnauthorized(err)) return
    actionError.value = actionFailure('全部标为已读失败', err)
    ElMessage.error(actionError.value)
  } finally {
    markingAll.value = false
  }
}

function openLink(link: string | null) {
  if (!link) return
  if (!link.startsWith('/') || link.startsWith('//')) {
    ElMessage.warning('该通知链接不是站内地址，无法打开')
    return
  }
  void router.push(link)
}

onMounted(() => void load(false))

defineExpose({ refresh })
</script>

<template>
  <section class="notice-section" aria-labelledby="notifications-title">
    <div class="notice-toolbar">
      <div class="notice-toolbar__copy">
        <p class="eyebrow">INBOX</p>
        <h2 id="notifications-title">站内通知</h2>
        <p>报表生成、数据备份等系统消息会集中显示在这里；未读消息也会同步到顶部计数。</p>
      </div>
      <div class="notice-toolbar__actions">
        <span class="unread-counter" :class="{ 'is-zero': unread === 0 }">
          未读 <strong>{{ unread }}</strong> 条
        </span>
        <button
          class="btn btn--line notice-readall"
          type="button"
          :disabled="unread === 0 || busy || markingAll || markingId !== null"
          @click="markAllRead"
        >
          {{ markingAll ? '正在标记…' : '全部标为已读' }}
        </button>
      </div>
    </div>

    <div v-if="actionError" class="inline-alert inline-alert--bad" role="alert">
      <WarningFilled aria-hidden="true" />
      <span>{{ actionError }}</span>
      <button class="inline-alert__dismiss" type="button" @click="actionError = ''">关闭</button>
    </div>

    <div v-if="loading && !loaded" class="notice-skeleton panel" aria-busy="true" aria-label="正在读取站内通知">
      <div v-for="index in 3" :key="index" class="notice-skeleton__row">
        <span class="skeleton notice-skeleton__dot"></span>
        <div class="notice-skeleton__copy">
          <span class="skeleton" style="width: 160px; height: 11px"></span>
          <span class="skeleton" style="width: 46%; height: 17px"></span>
          <span class="skeleton" style="width: 86%; height: 10px"></span>
        </div>
      </div>
    </div>

    <div v-else-if="!notifications.length" class="notice-empty panel" :role="error ? 'alert' : 'status'">
      <div class="notice-empty__mark" aria-hidden="true">
        <WarningFilled v-if="error" />
        <Bell v-else />
      </div>
      <strong>{{ error ? '读取站内通知失败' : '暂无站内通知' }}</strong>
      <p v-if="error">{{ error }}</p>
      <p v-else>报表生成、数据备份等系统消息会出现在这里，并同步到顶部未读计数。</p>
      <button class="btn btn--primary" type="button" :disabled="refreshing" @click="refresh(false)">
        {{ refreshing ? '正在读取…' : error ? '重试' : '重新读取' }}
      </button>
    </div>

    <template v-else>
      <div v-if="error" class="inline-alert" role="alert">
        <WarningFilled aria-hidden="true" />
        <span>本次刷新失败：{{ error }}。以下保留最近一次成功的数据。</span>
        <button class="text-link inline-alert__retry" type="button" :disabled="refreshing" @click="refresh(false)">
          重试
        </button>
      </div>

      <div class="notice-list panel" :class="{ 'is-refreshing': refreshing }" :aria-busy="refreshing">
        <article
          v-for="item in notifications"
          :key="item.id"
          class="notice-item"
          :class="{ 'is-unread': !item.read_at }"
        >
          <span class="notice-item__dot" aria-hidden="true"></span>
          <div class="notice-item__main">
            <header class="notice-item__meta">
              <span class="notice-cat" :class="`notice-cat--${categoryMeta(item.category).tone}`">
                {{ categoryMeta(item.category).label }}
              </span>
              <span v-if="!item.read_at" class="read-state read-state--unread">未读</span>
              <span v-else class="read-state">已读</span>
              <time class="notice-time mono" :datetime="item.created_at">
                {{ formatDateTime(item.created_at) }}
              </time>
            </header>

            <h3 class="notice-title">{{ item.title }}</h3>
            <p class="notice-message">{{ item.message }}</p>

            <footer class="notice-foot">
              <span class="notice-read-meta">
                <template v-if="item.read_at">
                  已读 · {{ item.read_by || '—' }} · {{ formatDateTime(item.read_at) }}
                </template>
                <template v-else>尚未读取</template>
              </span>
              <div class="notice-actions">
                <button
                  v-if="!item.read_at"
                  class="notice-action notice-action--read"
                  type="button"
                  :disabled="busy || markingAll || markingId !== null"
                  @click="markRead(item)"
                >
                  {{ markingId === item.id ? '标记中…' : '标为已读' }}
                </button>
                <button
                  v-if="item.link"
                  class="notice-action notice-action--link"
                  type="button"
                  :aria-label="`查看相关页面 ${item.link}`"
                  @click="openLink(item.link)"
                >
                  查看相关页面
                  <code>{{ item.link }}</code>
                  <ArrowRight aria-hidden="true" />
                </button>
              </div>
            </footer>
          </div>
        </article>
      </div>
    </template>

  </section>
</template>

<style scoped>
.notice-toolbar {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px 18px;
  margin-bottom: 14px;
}

.notice-toolbar__copy {
  min-width: 0;
}

.eyebrow {
  margin: 0 0 4px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.14em;
  line-height: 1.2;
}

.notice-toolbar h2 {
  margin: 0;
  color: var(--text);
  font-family: var(--font-display);
  font-size: 22px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: 0.01em;
}

.notice-toolbar__copy > p:last-child {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
}

.notice-toolbar__actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.unread-counter {
  display: inline-flex;
  align-items: baseline;
  gap: 4px;
  min-height: 36px;
  padding: 5px 10px;
  color: var(--muted);
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 3px;
  font-size: 11px;
  line-height: 1.2;
}

.unread-counter strong {
  color: var(--amber-deep);
  font-family: var(--font-display);
  font-size: 18px;
  font-weight: 700;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}

.unread-counter.is-zero strong {
  color: var(--muted-2);
}

.notice-readall {
  height: 36px;
  font-size: 12px;
}

.inline-alert {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-bottom: 12px;
  padding: 10px 13px;
  color: #8c4d0d;
  background: var(--amber-soft);
  border: 1px solid rgba(184, 116, 16, 0.22);
  border-radius: 3px;
  font-size: 12px;
  line-height: 1.6;
}

.inline-alert > svg {
  flex: 0 0 auto;
  width: 14px;
  height: 14px;
  margin-top: 2px;
}

.inline-alert--bad {
  color: #8e3c2e;
  background: var(--coral-soft);
  border-color: rgba(216, 90, 70, 0.22);
}

.inline-alert__retry,
.inline-alert__dismiss {
  flex: 0 0 auto;
  margin-left: auto;
  padding: 0;
  color: inherit;
  background: transparent;
  border: 0;
  font-size: 11.5px;
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 3px;
  white-space: nowrap;
  cursor: pointer;
}

.inline-alert__retry:disabled {
  opacity: 0.5;
  cursor: default;
}

.notice-skeleton {
  padding: 4px 18px;
  overflow: hidden;
}

.notice-skeleton__row {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 16px 0;
  border-bottom: 1px solid #e5ece7;
}

.notice-skeleton__row:last-child {
  border-bottom: 0;
}

.notice-skeleton__dot {
  flex: 0 0 auto;
  width: 8px;
  height: 8px;
  margin-top: 8px;
  border-radius: 50%;
}

.notice-skeleton__copy {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.notice-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 46px 22px 48px;
  text-align: center;
}

.notice-empty__mark {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  margin-bottom: 13px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 50%;
}

.notice-empty__mark svg {
  width: 19px;
  height: 19px;
}

.notice-empty strong {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 17px;
  font-weight: 600;
}

.notice-empty p {
  max-width: 32em;
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.notice-empty .btn {
  margin-top: 16px;
}

.notice-list {
  position: relative;
  overflow: hidden;
}

.notice-list.is-refreshing::before {
  content: '';
  position: absolute;
  z-index: 2;
  top: 0;
  left: 0;
  width: 34%;
  height: 2px;
  background: var(--aqua);
  animation: notice-progress 1s ease-in-out infinite;
}

@keyframes notice-progress {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(400%);
  }
}

.notice-item {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 15px 18px 14px;
  border-bottom: 1px solid #e2eae4;
  min-width: 0;
}

.notice-item:last-child {
  border-bottom: 0;
}

.notice-item.is-unread {
  background: #fcfaf5;
  box-shadow: inset 2px 0 0 var(--amber);
}

.notice-item__dot {
  flex: 0 0 auto;
  width: 7px;
  height: 7px;
  margin-top: 7px;
  background: #c6d3cd;
  border-radius: 50%;
}

.notice-item.is-unread .notice-item__dot {
  background: var(--amber);
  box-shadow: 0 0 0 4px rgba(240, 163, 46, 0.14);
}

.notice-item__main {
  flex: 1;
  min-width: 0;
}

.notice-item__meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px 7px;
}

.notice-cat {
  display: inline-flex;
  align-items: center;
  min-height: 21px;
  padding: 1px 8px;
  color: var(--muted);
  background: #eef2ee;
  border: 1px solid var(--line);
  border-radius: 999px;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.2;
  white-space: nowrap;
}

.notice-cat--report {
  color: #146f66;
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.18);
}

.notice-cat--backup {
  color: #8b5a0c;
  background: var(--amber-soft);
  border-color: rgba(184, 116, 16, 0.2);
}

.notice-cat--alert {
  color: #a43a2a;
  background: var(--coral-soft);
  border-color: rgba(216, 90, 70, 0.2);
}

.read-state {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--muted-2);
  font-size: 10.5px;
  line-height: 1.2;
  white-space: nowrap;
}

.read-state--unread {
  color: var(--amber-deep);
  font-weight: 600;
}

.read-state--unread::before {
  content: '';
  width: 5px;
  height: 5px;
  background: var(--amber);
  border-radius: 50%;
}

.notice-time {
  margin-left: auto;
  color: var(--muted-2);
  font-size: 10px;
  white-space: nowrap;
}

.notice-title {
  margin: 7px 0 0;
  color: var(--ink-2);
  font-family: var(--font-display);
  font-size: 16px;
  font-weight: 700;
  line-height: 1.38;
  letter-spacing: 0.005em;
  overflow-wrap: anywhere;
}

.notice-item.is-unread .notice-title {
  color: var(--text);
}

.notice-message {
  margin: 5px 0 0;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.notice-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin-top: 8px;
}

.notice-read-meta {
  min-width: 0;
  color: var(--muted-2);
  font-size: 10px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.notice-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
  margin-left: auto;
}

.notice-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  min-height: 29px;
  padding: 0 8px;
  color: var(--aqua);
  background: transparent;
  border: 1px solid transparent;
  border-radius: 3px;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.2;
  cursor: pointer;
  flex-wrap: wrap;
}

.notice-action:disabled {
  opacity: 0.5;
  cursor: default;
}

.notice-action--read:hover:not(:disabled) {
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.22);
}

.notice-action--link {
  color: var(--ink-2);
  background: var(--surface);
  border-color: var(--line);
}

.notice-action--link:hover {
  background: var(--surface-2);
  border-color: var(--aqua);
}

.notice-action--link code {
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.notice-action--link svg {
  width: 12px;
  height: 12px;
  flex: 0 0 auto;
}

@media (max-width: 680px) {
  .notice-toolbar {
    align-items: flex-start;
    flex-direction: column;
    gap: 10px;
  }

  .notice-toolbar__actions {
    width: 100%;
    justify-content: space-between;
  }

  .notice-item {
    gap: 9px;
    padding: 13px 12px;
  }

  .notice-time {
    width: 100%;
    margin-left: 0;
  }

  .notice-foot {
    align-items: flex-start;
    flex-direction: column;
  }

  .notice-actions {
    width: 100%;
    margin-left: 0;
  }

  .notice-action--link {
    max-width: 100%;
  }
}

@media (max-width: 420px) {
  .notice-toolbar h2 {
    font-size: 20px;
  }

  .notice-readall {
    flex: 1;
  }

  .notice-skeleton {
    padding: 2px 12px;
  }
}
</style>
