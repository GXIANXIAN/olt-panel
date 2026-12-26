<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh, WarningFilled } from '@element-plus/icons-vue'

import PageHeader from '@/components/PageHeader.vue'
import StatusPill from '@/components/StatusPill.vue'
import { ApiError, errorText, fetchDevice, updateDevice } from '@/api'
import type { Device, DeviceUpdatePayload, FreshnessMeta } from '@/api/types'
import { formatDateTime } from '@/lib/format'
import { deviceHealthMeta } from '@/lib/status'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()

const device = ref<Device | null>(null)
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const saveError = ref('')
const form = reactive({
  name: '',
  host: '',
  port: '161',
  community: '',
  password: '',
})

let loadToken = 0
let refreshTimer: number | undefined

const isAdmin = computed(() => auth.user?.role === 'admin')
const isSnmp = computed(() => device.value?.mode === 'snmp')
const canEdit = computed(() => isAdmin.value && isSnmp.value)
const meta = computed<FreshnessMeta | null>(() => {
  const value = device.value
  if (!value) return null
  return {
    last_poll_at: value.last_poll_at,
    last_success_at: value.last_success_at,
    data_stale: value.data_stale,
    stale_after_seconds: value.stale_after_seconds,
    poll_interval_seconds: value.poll_interval_seconds,
    device_status: value.status,
    poll_duration_ms: value.poll_duration_ms,
    last_error: value.last_error,
  }
})
const health = computed(() =>
  deviceHealthMeta(meta.value ?? { device_status: 'unknown', data_stale: true }),
)
const dirty = computed(() => {
  const value = device.value
  if (!value) return false
  return (
    form.name.trim() !== value.name ||
    form.host.trim() !== value.host ||
    form.port.trim() !== String(value.snmp_port) ||
    form.community !== ''
  )
})

function syncForm(value: Device) {
  form.name = value.name
  form.host = value.host
  form.port = String(value.snmp_port)
  form.community = ''
  form.password = ''
}

function resetForm() {
  if (device.value) syncForm(device.value)
  saveError.value = ''
}

function isValidIPv4(value: string): boolean {
  const parts = value.split('.')
  return (
    parts.length === 4 &&
    parts.every(
      (part) =>
        /^\d{1,3}$/.test(part) &&
        Number(part) <= 255 &&
        (part.length === 1 || !part.startsWith('0')),
    )
  )
}

function isValidHostname(value: string): boolean {
  return /^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(?:\.(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?))*$/.test(
    value,
  )
}

function validateForm(): string {
  const name = form.name.trim()
  if (!name) return '请输入设备名称'
  if (name.length > 100) return '设备名称不能超过 100 个字符'
  const host = form.host.trim()
  if (!host) return '请输入 OLT 管理地址'
  if ((/^[\d.]+$/.test(host) && !isValidIPv4(host)) || (!isValidIPv4(host) && !isValidHostname(host))) {
    return 'OLT 管理地址须为 IPv4 地址或有效主机名，例如 192.0.2.10'
  }
  const portText = form.port.trim()
  if (!/^\d+$/.test(portText) || Number(portText) < 1 || Number(portText) > 65535) {
    return 'SNMP 端口需为 1–65535 的整数'
  }
  if (form.community) {
    if (form.community.trim() !== form.community) {
      return '只读 community 首尾不能包含空白字符'
    }
    if (form.community.length < 8 || form.community.length > 128) {
      return '只读 community 长度需为 8–128 个字符'
    }
    if (/[\s\x00-\x1f\x7f]/.test(form.community)) {
      return '只读 community 不能包含空白或控制字符'
    }
  }
  if (!form.password) return '请输入当前管理员密码以确认修改'
  return ''
}

async function load(silent = false) {
  const token = ++loadToken
  if (!silent) loading.value = true
  try {
    const data = await fetchDevice()
    if (token !== loadToken) return
    device.value = data
    syncForm(data)
    error.value = ''
  } catch (err) {
    if (token !== loadToken) return
    if (err instanceof ApiError && err.status === 401) {
      auth.clear()
      await router.replace({ name: 'login' })
      return
    }
    error.value = errorText(err)
  } finally {
    if (token === loadToken) loading.value = false
  }
}

async function save() {
  if (!device.value || !canEdit.value || saving.value) return
  saveError.value = ''
  const message = validateForm()
  if (message) {
    saveError.value = message
    return
  }

  const current = device.value
  const nextName = form.name.trim()
  const nextHost = form.host.trim()
  const nextPort = Number(form.port.trim())
  const addressChanged = nextHost !== current.host || nextPort !== current.snmp_port
  const communityChanged = form.community !== ''
  const targetChanged = addressChanged || communityChanged
  const changes: string[] = []
  if (addressChanged) changes.push(`轮询地址 ${current.host}:${current.snmp_port} → ${nextHost}:${nextPort}`)
  if (communityChanged) changes.push('只读 community 将更新为新的值')
  if (nextName !== current.name) changes.push('设备名称将更新')
  const detail = changes.length ? changes.join('；') : '当前轮询目标未改变'
  const consequence = targetChanged
    ? ' 保存后只修改面板本地配置，不会修改 OLT；面板会立即发起新一轮轮询，首次成功前显示“等待首次轮询”。'
    : ' 本次只更新面板本地配置，不会修改 OLT。'

  try {
    await ElMessageBox.confirm(detail + '。' + consequence, '确认保存轮询设置', {
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      type: targetChanged ? 'warning' : 'info',
      distinguishCancelAndClose: true,
    })
  } catch {
    return
  }

  saving.value = true
  try {
    const payload: DeviceUpdatePayload = {
      name: nextName,
      host: nextHost,
      snmp_port: nextPort,
      current_password: form.password,
    }
    if (form.community) payload.community_ro = form.community
    const updated = await updateDevice(payload)
    device.value = updated
    syncForm(updated)
    ElMessage.success(
      targetChanged
        ? '轮询目标已更新，面板正在使用新地址'
        : '轮询设置已保存',
    )
    if (targetChanged) {
      if (refreshTimer !== undefined) window.clearTimeout(refreshTimer)
      refreshTimer = window.setTimeout(() => void load(true), 2600)
    }
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      auth.clear()
      await router.replace({ name: 'login' })
      return
    }
    saveError.value = errorText(err)
    ElMessage.error(saveError.value)
  } finally {
    saving.value = false
  }
}

onMounted(() => void load(false))
onUnmounted(() => {
  if (refreshTimer !== undefined) window.clearTimeout(refreshTimer)
})
</script>

<template>
  <div class="page">
    <PageHeader
      title="轮询设置"
      subtitle="修改面板使用的 OLT 管理地址与只读 SNMP 参数；不会向 OLT 下发任何配置。"
      :meta="meta"
      :refreshing="loading"
      @refresh="load(false)"
    />

    <div v-if="error" class="inline-alert" role="alert">
      <WarningFilled aria-hidden="true" />
      <span>{{ error }}</span>
      <button class="text-link" type="button" @click="load(false)">重试</button>
    </div>

    <div v-if="!device && loading" class="settings-skeleton">
      <div class="skeleton" style="height: 126px"></div>
      <div class="skeleton" style="height: 470px; margin-top: 16px"></div>
    </div>

    <div v-else-if="!device" class="state-block" role="alert">
      <div>
        <strong>读不到轮询配置</strong>
        <span>{{ error || '监控服务没有返回设备配置。' }}</span>
      </div>
      <button class="btn btn--line" type="button" @click="load(false)">重新读取</button>
    </div>

    <template v-else>
      <div class="settings-grid">
        <section class="panel settings-card" aria-labelledby="settings-form-title">
          <div class="target-strip">
            <div class="target-strip__copy">
              <span class="target-strip__label">当前轮询目标</span>
              <strong class="mono">
                {{ device.host }}<span class="target-strip__colon">:</span>{{ device.snmp_port }}
              </strong>
              <span class="target-strip__sub">总览页“管理地址”与实际 SNMP 轮询读取同一个字段</span>
            </div>
            <div class="target-strip__pills">
              <StatusPill :tone="isSnmp ? 'info' : 'muted'" :label="isSnmp ? 'SNMP 只读' : '模拟数据'" />
              <StatusPill :tone="health.tone" :label="health.label" />
            </div>
          </div>

          <div class="form-head">
            <div>
              <h2 id="settings-form-title">修改轮询目标</h2>
              <p>保存后，新地址立即用于下一轮 SNMP 轮询；管理员密码用于二次确认。</p>
            </div>
            <Refresh class="form-head__icon" aria-hidden="true" />
          </div>

          <div v-if="!isAdmin" class="notice notice--warn">
            <WarningFilled aria-hidden="true" />
            <span>当前账号不是管理员，只能查看轮询设置，不能保存修改。</span>
          </div>
          <div v-else-if="!isSnmp" class="notice notice--warn">
            <WarningFilled aria-hidden="true" />
            <span>当前面板运行在模拟数据模式，不能修改轮询目标。生产部署（SNMP 模式）下可编辑。</span>
          </div>
          <div v-if="device.last_error" class="notice notice--warn">
            <WarningFilled aria-hidden="true" />
            <span>最近一次轮询错误：{{ device.last_error }}</span>
          </div>
          <div v-if="saveError" class="notice notice--bad" role="alert">
            <WarningFilled aria-hidden="true" />
            <span>{{ saveError }}</span>
          </div>

          <form class="settings-form" novalidate @submit.prevent="save">
            <div class="fields">
              <label class="field field--full">
                <span class="field__label">设备名称</span>
                <el-input
                  v-model="form.name"
                  :disabled="!canEdit || saving"
                  maxlength="100"
                  placeholder="例如 MA5608T"
                  aria-label="设备名称"
                />
                <span class="field__hint">显示在总览标题与设备信息中，同时用于轮询日志。</span>
              </label>

              <label class="field">
                <span class="field__label">OLT 管理地址</span>
                <el-input
                  v-model="form.host"
                  :disabled="!canEdit || saving"
                  class="mono-input"
                  placeholder="例如 192.0.2.10"
                  aria-label="OLT 管理地址"
                  autocomplete="off"
                  spellcheck="false"
                />
                <span class="field__hint">IPv4 或主机名；保存后总览“管理地址”同步变化。</span>
              </label>

              <label class="field">
                <span class="field__label">SNMP 端口</span>
                <el-input
                  v-model="form.port"
                  :disabled="!canEdit || saving"
                  class="mono-input"
                  inputmode="numeric"
                  maxlength="5"
                  placeholder="161"
                  aria-label="SNMP 端口"
                  autocomplete="off"
                />
                <span class="field__hint">默认 UDP 161；范围 1–65535。</span>
              </label>

              <label class="field field--full">
                <span class="field__label">
                  只读 community
                  <span class="field__tag" :class="{ 'field__tag--set': device.community_configured }">
                    {{ device.community_configured ? '已配置' : '未配置' }}
                  </span>
                </span>
                <el-input
                  v-model="form.community"
                  type="password"
                  show-password
                  :disabled="!canEdit || saving"
                  placeholder="留空表示保持不变"
                  aria-label="新的只读 community"
                  autocomplete="new-password"
                />
                <span class="field__hint">
                  当前值不会回显或写入日志；仅更换 OLT/community 时填写，8–128 个字符且不含空白。
                </span>
              </label>

              <label class="field field--full">
                <span class="field__label">管理员密码确认</span>
                <el-input
                  v-model="form.password"
                  type="password"
                  show-password
                  :disabled="!canEdit || saving"
                  placeholder="输入当前登录账号的密码"
                  aria-label="管理员密码确认"
                  autocomplete="current-password"
                />
                <span class="field__hint">保存前重新验证身份；密码仅用于本次确认，不写入日志或审计参数。</span>
              </label>
            </div>

            <div class="form-actions">
              <button
                class="btn btn--primary form-actions__save"
                type="submit"
                :disabled="!canEdit || saving || !dirty"
              >
                <span>{{ saving ? '正在保存…' : '保存轮询设置' }}</span>
              </button>
              <button
                class="btn btn--line"
                type="button"
                :disabled="saving || !dirty"
                @click="resetForm"
              >
                放弃更改
              </button>
              <span class="form-actions__note">只修改面板本地数据库 · 不写 OLT</span>
            </div>
          </form>
        </section>

        <aside class="settings-aside">
          <section class="panel side-card" aria-labelledby="scope-title">
            <p class="side-card__kicker">变更范围</p>
            <h2 id="scope-title">地址变更会改变什么</h2>
            <ul class="side-list">
              <li>
                <strong>OLT 管理地址（本页）</strong>
                <span>同时用于实际 SNMP 轮询和总览页显示的“管理地址”。保存后两者一起变化，不需要改 .env 或代码。</span>
              </li>
              <li>
                <strong>面板访问地址（宿主机 LAN IP）</strong>
                <span>不在此页修改。它由部署机 .env 的 PANEL_BIND_IP 与 Compose 端口决定；更换时还需同步 OLT ACL 2000 放行新的源 IP。</span>
              </li>
              <li>
                <strong>更换 OLT 之前</strong>
                <span>确认新地址可达、只读 SNMP 已开启、ACL 已放行 宿主机 源 IP；community 不同则在本页填写新值。</span>
              </li>
              <li>
                <strong>只读边界</strong>
                <span>这里只更新面板的轮询目标，不会向 OLT 发送 SET，也不会修改 OLT 的任何配置。</span>
              </li>
            </ul>
          </section>

          <section class="panel side-card side-card--meta" aria-labelledby="state-title">
            <p class="side-card__kicker">当前状态</p>
            <h2 id="state-title">面板侧配置</h2>
            <dl class="side-facts">
              <div>
                <dt>轮询模式</dt>
                <dd>{{ isSnmp ? 'SNMP v2c 只读' : '模拟数据' }}</dd>
              </div>
              <div>
                <dt>最后成功同步</dt>
                <dd>{{ formatDateTime(device.last_success_at) }}</dd>
              </div>
              <div>
                <dt>最后轮询</dt>
                <dd>{{ formatDateTime(device.last_poll_at) }}</dd>
              </div>
              <div>
                <dt>轮询间隔</dt>
                <dd>15 秒（启动到启动）</dd>
              </div>
              <div>
                <dt>只读 community</dt>
                <dd>{{ device.community_configured ? '已加密保存' : '未配置' }}</dd>
              </div>
              <div>
                <dt>轮询源 IP</dt>
                <dd>需在 OLT ACL 放行 宿主机 LAN IP</dd>
              </div>
            </dl>
            <p class="side-foot">
              保存变更后面板会立即发起新轮询；首次成功前显示“等待首次轮询”。地址不可达时保留旧快照并显示错误，不会静默伪装成新数据。
            </p>
          </section>
        </aside>
      </div>
    </template>
  </div>
</template>

<style scoped>
.inline-alert {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  margin-bottom: 14px;
  padding: 10px 13px;
  color: #8c4d0d;
  background: var(--amber-soft);
  border: 1px solid rgba(184, 116, 16, 0.22);
  border-radius: 3px;
  font-size: 12.5px;
}

.inline-alert > svg {
  width: 15px;
  height: 15px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.inline-alert .text-link {
  margin-left: auto;
  border: 0;
  background: transparent;
  cursor: pointer;
  white-space: nowrap;
}

.settings-skeleton {
  display: flex;
  flex-direction: column;
}

.settings-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(290px, 0.75fr);
  gap: 24px;
  align-items: start;
}

.settings-card {
  min-width: 0;
  padding: 22px 24px 24px;
}

.target-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 18px 20px;
  color: #eef5ef;
  background:
    radial-gradient(circle at 100% 0%, rgba(122, 223, 209, 0.14), transparent 42%),
    var(--ink);
  border-radius: 7px;
}

.target-strip__copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.target-strip__label {
  color: rgba(238, 245, 239, 0.5);
  font-size: 10.5px;
  letter-spacing: 0.05em;
}

.target-strip strong {
  color: #f3f8f2;
  font-family: var(--font-display);
  font-size: 29px;
  font-weight: 600;
  line-height: 1.15;
  letter-spacing: 0.01em;
  overflow-wrap: anywhere;
}

.target-strip__colon {
  margin: 0 2px;
  color: rgba(238, 245, 239, 0.42);
}

.target-strip__sub {
  color: rgba(238, 245, 239, 0.45);
  font-size: 10.5px;
}

.target-strip__pills {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  justify-content: flex-end;
}

.form-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  margin: 25px 0 16px;
}

.form-head h2 {
  margin: 0 0 4px;
  font-family: var(--font-display);
  font-size: 21px;
  font-weight: 700;
}

.form-head p {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}

.form-head__icon {
  width: 18px;
  height: 18px;
  flex: 0 0 auto;
  margin-top: 3px;
  color: var(--muted-2);
}

.notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 14px;
  padding: 10px 12px;
  border-radius: 3px;
  font-size: 12px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.notice > svg {
  width: 14px;
  height: 14px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.notice--warn {
  color: #844f0b;
  background: var(--amber-soft);
  border: 1px solid rgba(184, 116, 16, 0.22);
}

.notice--bad {
  color: #8e3c2e;
  background: var(--coral-soft);
  border: 1px solid rgba(216, 90, 70, 0.2);
}

.fields {
  display: grid;
  grid-template-columns: minmax(0, 1.25fr) minmax(150px, 0.75fr);
  gap: 17px 16px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.field--full {
  grid-column: 1 / -1;
}

.field__label {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 7px;
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.field__tag {
  padding: 1px 6px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 2px;
  font-size: 9.5px;
  font-weight: 500;
  letter-spacing: 0;
}

.field__tag--set {
  color: #146f66;
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.18);
}

.field__hint {
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.55;
}

.field :deep(.el-input__wrapper) {
  min-height: 42px;
  background: var(--surface-2);
  box-shadow: 0 0 0 1px transparent inset;
}

.field :deep(.el-input__wrapper.is-focus) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.field :deep(.el-input.is-disabled .el-input__wrapper) {
  background: #eef2ee;
  box-shadow: 0 0 0 1px var(--line) inset;
}

.field :deep(.mono-input .el-input__inner) {
  font-family: var(--font-mono);
  letter-spacing: 0.02em;
}

.form-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 9px;
  margin-top: 21px;
  padding-top: 17px;
  border-top: 1px solid var(--line);
}

.form-actions__save {
  min-width: 142px;
  height: 40px;
}

.form-actions .btn--line {
  height: 40px;
}

.form-actions__note {
  margin-left: auto;
  color: var(--muted-2);
  font-size: 10.5px;
}

.settings-aside {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

.side-card {
  padding: 18px 18px 17px;
}

.side-card__kicker {
  margin: 0 0 6px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.1em;
}

.side-card h2 {
  margin: 0 0 9px;
  font-family: var(--font-display);
  font-size: 17px;
  font-weight: 700;
}

.side-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.side-list li {
  padding: 10px 0;
  border-bottom: 1px solid #e2eae4;
}

.side-list li:first-child {
  padding-top: 3px;
}

.side-list li:last-child {
  padding-bottom: 0;
  border-bottom: 0;
}

.side-list strong {
  display: block;
  margin-bottom: 2px;
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
}

.side-list span {
  display: block;
  color: var(--muted);
  font-size: 11px;
  line-height: 1.7;
}

.side-facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 15px;
  margin: 0;
}

.side-facts > div {
  min-width: 0;
  padding: 8px 0;
  border-bottom: 1px solid #e2eae4;
}

.side-facts dt {
  margin-bottom: 3px;
  color: var(--muted);
  font-size: 10px;
}

.side-facts dd {
  margin: 0;
  color: var(--text);
  font-size: 11px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.side-foot {
  margin: 11px 0 0;
  padding-top: 10px;
  color: var(--muted);
  border-top: 1px solid var(--line);
  font-size: 10.5px;
  line-height: 1.65;
}

@media (max-width: 1080px) {
  .settings-grid {
    grid-template-columns: 1fr;
  }
  .settings-aside {
    display: grid;
    grid-template-columns: 1fr 1fr;
  }
}

@media (max-width: 680px) {
  .settings-card {
    padding: 16px 14px 17px;
  }
  .target-strip {
    padding: 15px 14px;
  }
  .target-strip strong {
    font-size: 23px;
  }
  .fields {
    grid-template-columns: 1fr;
  }
  .form-actions__note {
    width: 100%;
    margin-left: 0;
  }
  .settings-aside {
    display: flex;
  }
}
</style>
