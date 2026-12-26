<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import type { Component } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Check,
  Close,
  EditPen,
  InfoFilled,
  Key,
  Lock,
  Operation,
  Plus,
  Refresh,
  Unlock,
  User,
  View,
  WarningFilled,
} from '@element-plus/icons-vue'

import PageHeader from '@/components/PageHeader.vue'
import StatusPill from '@/components/StatusPill.vue'
import { ApiError, apiRequest, errorText } from '@/api/http'
import { formatDateTime } from '@/lib/format'
import { useAuthStore } from '@/stores/auth'

type Role = 'admin' | 'operator' | 'viewer'
type RoleTone = 'amber' | 'aqua' | 'muted'

interface UserRow {
  id: number
  username: string
  role: string
  disabled: boolean
  created_at: string
  last_login_at: string | null
}

interface RoleMeta {
  value: Role
  label: string
  en: string
  tagline: string
  summary: string
  duties: string[]
  limit: string
  tone: RoleTone
  icon: Component
}

interface PasswordCheck {
  label: string
  ok: boolean
}

const USERNAME_RE = /^[A-Za-z0-9_.-]{3,32}$/

const ROLES: RoleMeta[] = [
  {
    value: 'admin',
    label: '管理员',
    en: 'admin',
    tagline: '全部权限',
    summary: '可访问面板全部功能，并负责账号、审计与系统维护。',
    duties: [
      '管理用户、角色与登录状态',
      '查看并导出审计日志',
      '确认 / 忽略 / 恢复告警，生成 / 下载报表',
      '修改轮询设置、告警规则并管理本地备份',
      '执行 ONU 管理写操作（高危操作需再验密码）',
    ],
    limit: '无额外限制，可管理全部面板功能',
    tone: 'amber',
    icon: Key,
  },
  {
    value: 'operator',
    label: '操作员',
    en: 'operator',
    tagline: '值班操作',
    summary: '负责日常告警处置、报表导出与受控 ONU 管理，不涉及账号与系统管理。',
    duties: [
      '确认 / 忽略 / 恢复告警',
      '生成 / 下载报表',
      '执行已验证的 ONU 管理写操作（高危需再验当前密码）',
      '查看总览、机框、ONU 与告警数据',
    ],
    limit: '不包含：用户管理、审计日志、本地备份、系统与告警规则修改，以及写功能暂停/恢复',
    tone: 'aqua',
    icon: Operation,
  },
  {
    value: 'viewer',
    label: '只读查看者',
    en: 'viewer',
    tagline: '只读',
    summary: '仅可查看监控数据，不产生任何写操作。',
    duties: ['查看总览、机框、ONU 与告警数据', '只读访问，不触发任何配置变更'],
    limit: '不可确认 / 忽略 / 恢复告警，不可生成 / 下载报表，不可进入 ONU 管理、用户、审计与报表页',
    tone: 'muted',
    icon: View,
  },
]

const auth = useAuthStore()
const router = useRouter()

const users = ref<UserRow[]>([])
const loading = ref(true)
const refreshing = ref(false)
const error = ref('')
const actionError = ref('')
const togglingId = ref<number | null>(null)

const createOpen = ref(false)
const createSaving = ref(false)
const createError = ref('')
const createForm = reactive({
  username: '',
  password: '',
  confirm: '',
  role: 'viewer' as Role,
})

const roleOpen = ref(false)
const roleSaving = ref(false)
const roleError = ref('')
const roleTarget = ref<UserRow | null>(null)
const roleDraft = ref<Role>('viewer')

const resetOpen = ref(false)
const resetSaving = ref(false)
const resetError = ref('')
const resetTarget = ref<UserRow | null>(null)
const resetForm = reactive({ password: '', confirm: '' })

let usersToken = 0

const subtitle = '管理面板账号与角色，控制谁可以操作告警、导出报表或管理系统。'

const currentUserId = computed<number | null>(() => auth.user?.id ?? null)
const currentUsername = computed(() => auth.user?.username ?? '—')
const currentRoleLabel = computed(() => roleLabel(auth.user?.role))

const activeCount = computed(() => users.value.filter((user) => !user.disabled).length)
const disabledCount = computed(() => users.value.filter((user) => user.disabled).length)

const createChecks = computed<PasswordCheck[]>(() => passwordChecks(createForm.password))
const createPolicyOk = computed(() => createChecks.value.every((item) => item.ok))
const resetChecks = computed<PasswordCheck[]>(() => passwordChecks(resetForm.password))
const resetPolicyOk = computed(() => resetChecks.value.every((item) => item.ok))

const roleDirty = computed(
  () => roleTarget.value !== null && roleDraft.value !== roleTarget.value.role,
)
const rolePromotionWarning = computed(
  () =>
    roleTarget.value !== null &&
    roleDraft.value === 'admin' &&
    roleTarget.value.role !== 'admin',
)
const resetSelf = computed(
  () => resetTarget.value !== null && isSelf(resetTarget.value),
)

function isRole(value: string): value is Role {
  return value === 'admin' || value === 'operator' || value === 'viewer'
}

function roleMeta(value: string | null | undefined): RoleMeta | null {
  if (!value) return null
  return ROLES.find((role) => role.value === value) ?? null
}

function roleLabel(value: string | null | undefined): string {
  if (!value) return '—'
  return roleMeta(value)?.label ?? value
}

function roleToneClass(value: string): string {
  return `role-badge--${roleMeta(value)?.tone ?? 'muted'}`
}

function isSelf(user: UserRow): boolean {
  return currentUserId.value !== null && user.id === currentUserId.value
}

function initials(username: string): string {
  const text = username.trim()
  return text ? text.slice(0, 2).toUpperCase() : '??'
}

function passwordChecks(password: string): PasswordCheck[] {
  return [
    { label: '至少 10 个字符', ok: password.length >= 10 },
    {
      label: '同时包含字母和数字',
      ok: /[A-Za-z]/.test(password) && /\d/.test(password),
    },
    { label: '不超过 128 个字符', ok: password.length > 0 && password.length <= 128 },
    {
      label: '首尾不含空白字符',
      ok: password.length > 0 && password.trim() === password,
    },
  ]
}

function passwordError(password: string): string {
  if (!password) return '请输入密码'
  if (password.length < 10) return '密码至少 10 个字符'
  if (password.length > 128) return '密码不能超过 128 个字符'
  if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
    return '密码需同时包含字母和数字'
  }
  if (password.trim() !== password) return '密码首尾不能包含空白字符'
  return ''
}

async function redirectIfUnauthorized(err: unknown): Promise<boolean> {
  if (err instanceof ApiError && err.status === 401) {
    auth.clear()
    await router.replace({ name: 'login' })
    return true
  }
  return false
}

async function loadUsers(silent = false): Promise<void> {
  const token = ++usersToken
  if (silent) refreshing.value = true
  else loading.value = true
  try {
    const data = await apiRequest<UserRow[]>('/users')
    if (token !== usersToken) return
    users.value = Array.isArray(data) ? data : []
    error.value = ''
  } catch (err) {
    if (token !== usersToken) return
    if (await redirectIfUnauthorized(err)) return
    error.value = errorText(err)
  } finally {
    if (token === usersToken) {
      loading.value = false
      refreshing.value = false
    }
  }
}

async function refreshUsers(): Promise<void> {
  if (loading.value || refreshing.value) return
  await loadUsers(true)
}

function clearActionError(): void {
  actionError.value = ''
}

/* ---------- 新增用户 ---------- */

function openCreateDialog(): void {
  createError.value = ''
  createForm.username = ''
  createForm.password = ''
  createForm.confirm = ''
  createForm.role = 'viewer'
  createOpen.value = true
}

function closeCreateDialog(): void {
  if (createSaving.value) return
  createOpen.value = false
}

function onCreateClosed(): void {
  createForm.username = ''
  createForm.password = ''
  createForm.confirm = ''
  createForm.role = 'viewer'
  createError.value = ''
  createSaving.value = false
}

async function submitCreate(): Promise<void> {
  if (createSaving.value) return
  createError.value = ''
  const username = createForm.username.trim()
  if (!username) {
    createError.value = '请输入用户名'
    return
  }
  if (!USERNAME_RE.test(username)) {
    createError.value = '用户名需为 3–32 位字母、数字、点、下划线或短横线'
    return
  }
  if (users.value.some((user) => user.username === username)) {
    createError.value = '用户名已存在'
    return
  }
  if (!createForm.password) {
    createError.value = '请输入初始密码'
    return
  }
  const pwdProblem = passwordError(createForm.password)
  if (pwdProblem) {
    createError.value = pwdProblem
    return
  }
  if (createForm.password !== createForm.confirm) {
    createError.value = '两次输入的密码不一致'
    return
  }

  createSaving.value = true
  try {
    const created = await apiRequest<UserRow>('/users', {
      method: 'POST',
      body: {
        username,
        password: createForm.password,
        role: createForm.role,
      },
    })
    users.value = [...users.value.filter((user) => user.id !== created.id), created].sort(
      (left, right) => left.id - right.id,
    )
    createForm.password = ''
    createForm.confirm = ''
    createOpen.value = false
    ElMessage.success(`已新增用户 ${created.username}（${roleLabel(created.role)}）`)
    void loadUsers(true)
  } catch (err) {
    if (await redirectIfUnauthorized(err)) {
      createOpen.value = false
      return
    }
    createError.value = errorText(err)
  } finally {
    createSaving.value = false
  }
}

/* ---------- 修改角色 ---------- */

function openRoleDialog(user: UserRow): void {
  if (isSelf(user) || togglingId.value !== null) return
  roleTarget.value = user
  roleDraft.value = isRole(user.role) ? user.role : 'viewer'
  roleError.value = ''
  roleOpen.value = true
}

function closeRoleDialog(): void {
  if (roleSaving.value) return
  roleOpen.value = false
}

function onRoleClosed(): void {
  roleTarget.value = null
  roleError.value = ''
  roleSaving.value = false
}

function selectRoleDraft(role: Role): void {
  if (roleSaving.value) return
  roleDraft.value = role
  roleError.value = ''
}

async function submitRole(): Promise<void> {
  const target = roleTarget.value
  if (!target || roleSaving.value) return
  roleError.value = ''
  if (isSelf(target)) {
    roleError.value = '不能修改当前登录账号的角色'
    return
  }
  if (!isRole(roleDraft.value)) {
    roleError.value = '请选择有效角色'
    return
  }
  if (roleDraft.value === target.role) {
    roleError.value = '新角色与当前角色相同'
    return
  }
  roleSaving.value = true
  try {
    const updated = await apiRequest<UserRow>(`/users/${target.id}`, {
      method: 'PATCH',
      body: { role: roleDraft.value },
    })
    users.value = users.value.map((user) => (user.id === updated.id ? updated : user))
    roleOpen.value = false
    ElMessage.success(`已将 ${updated.username} 的角色修改为「${roleLabel(updated.role)}」`)
    void loadUsers(true)
  } catch (err) {
    if (await redirectIfUnauthorized(err)) {
      roleOpen.value = false
      return
    }
    roleError.value = errorText(err)
  } finally {
    roleSaving.value = false
  }
}

/* ---------- 启用 / 禁用 ---------- */

async function toggleDisabled(user: UserRow): Promise<void> {
  if (isSelf(user) || togglingId.value !== null) return
  actionError.value = ''
  if (!user.disabled) {
    togglingId.value = user.id
    try {
      await ElMessageBox.confirm(
        `禁用后，${user.username} 的现有登录会话会立即失效，且无法再次登录；之后可随时重新启用。`,
        `禁用账号「${user.username}」`,
        {
          confirmButtonText: '禁用账号',
          cancelButtonText: '取消',
          type: 'warning',
          distinguishCancelAndClose: true,
        },
      )
    } catch {
      togglingId.value = null
      return
    }
  } else {
    togglingId.value = user.id
  }

  try {
    const updated = await apiRequest<UserRow>(`/users/${user.id}`, {
      method: 'PATCH',
      body: { disabled: !user.disabled },
    })
    users.value = users.value.map((item) => (item.id === updated.id ? updated : item))
    ElMessage.success(updated.disabled ? `已禁用 ${updated.username}` : `已启用 ${updated.username}`)
    void loadUsers(true)
  } catch (err) {
    if (await redirectIfUnauthorized(err)) return
    actionError.value = `${user.disabled ? '启用' : '禁用'}账号「${user.username}」失败：${errorText(err)}`
    ElMessage.error(actionError.value)
  } finally {
    togglingId.value = null
  }
}

/* ---------- 重置密码 ---------- */

function openResetDialog(user: UserRow): void {
  if (togglingId.value !== null) return
  resetTarget.value = user
  resetForm.password = ''
  resetForm.confirm = ''
  resetError.value = ''
  resetOpen.value = true
}

function closeResetDialog(): void {
  if (resetSaving.value) return
  resetOpen.value = false
}

function onResetClosed(): void {
  resetTarget.value = null
  resetForm.password = ''
  resetForm.confirm = ''
  resetError.value = ''
  resetSaving.value = false
}

async function submitReset(): Promise<void> {
  const target = resetTarget.value
  if (!target || resetSaving.value) return
  resetError.value = ''
  if (!resetForm.password) {
    resetError.value = '请输入新密码'
    return
  }
  const pwdProblem = passwordError(resetForm.password)
  if (pwdProblem) {
    resetError.value = pwdProblem
    return
  }
  if (resetForm.password !== resetForm.confirm) {
    resetError.value = '两次输入的密码不一致'
    return
  }

  const selfReset = isSelf(target)
  resetSaving.value = true
  try {
    await apiRequest<{ ok: boolean; username: string }>(
      `/users/${target.id}/reset-password`,
      {
        method: 'POST',
        body: { new_password: resetForm.password },
      },
    )
    resetForm.password = ''
    resetForm.confirm = ''
    resetOpen.value = false
    if (selfReset) {
      ElMessage.success('密码已重置，请使用新密码重新登录')
      auth.clear()
      await router.replace({ name: 'login' })
      return
    }
    ElMessage.success(`已重置 ${target.username} 的密码，该账号的现有登录会话已失效`)
    void loadUsers(true)
  } catch (err) {
    if (await redirectIfUnauthorized(err)) {
      resetOpen.value = false
      return
    }
    resetError.value = errorText(err)
  } finally {
    resetSaving.value = false
  }
}

onMounted(() => void loadUsers(false))
</script>

<template>
  <div class="page users-page">
    <PageHeader
      title="用户与权限"
      :subtitle="subtitle"
      :refreshing="refreshing || loading"
      @refresh="refreshUsers"
    />

    <div v-if="error && users.length" class="inline-alert" role="alert">
      <WarningFilled aria-hidden="true" />
      <span class="inline-alert__text"
        >刷新用户列表失败：{{ error }}。以下保留最近一次成功加载的数据。</span
      >
      <span class="inline-alert__actions">
        <button class="text-link" type="button" @click="refreshUsers">重试</button>
      </span>
    </div>

    <section class="role-guide" aria-labelledby="role-guide-title">
      <div class="role-guide__head">
        <div>
          <p class="kicker">ROLE BOUNDARIES</p>
          <h2 id="role-guide-title">三种角色，各自能做什么</h2>
        </div>
        <p class="role-guide__hint">
          当前登录：<strong>{{ currentUsername }}</strong>
          <span class="role-guide__dot" aria-hidden="true">·</span>{{ currentRoleLabel }}
        </p>
      </div>

      <div class="role-grid">
        <article
          v-for="role in ROLES"
          :key="role.value"
          class="role-card"
          :class="[`role-card--${role.tone}`, { 'is-current': auth.user?.role === role.value }]"
        >
          <header class="role-card__head">
            <span class="role-card__icon" aria-hidden="true">
              <component :is="role.icon" />
            </span>
            <div class="role-card__title">
              <h3>
                {{ role.label }}
                <span v-if="auth.user?.role === role.value" class="role-card__current">当前账号</span>
              </h3>
              <span class="role-card__en mono">{{ role.en }}</span>
            </div>
            <span class="role-card__tag">{{ role.tagline }}</span>
          </header>
          <p class="role-card__desc">{{ role.summary }}</p>
          <ul class="role-card__list">
            <li v-for="duty in role.duties" :key="duty">
              <Check aria-hidden="true" />
              <span>{{ duty }}</span>
            </li>
          </ul>
          <p class="role-card__limit">
            <InfoFilled aria-hidden="true" />
            <span>{{ role.limit }}</span>
          </p>
        </article>
      </div>
    </section>

    <section class="accounts-section" aria-labelledby="accounts-title">
      <div class="accounts-head">
        <div>
          <p class="kicker">ACCOUNTS</p>
          <h2 id="accounts-title">账号列表</h2>
          <p class="accounts-head__sub">
            共 {{ users.length }} 个账号 · 已启用 {{ activeCount }} · 已禁用 {{ disabledCount }} ·
            时间按 Asia/Shanghai 显示
          </p>
        </div>
        <button class="btn btn--primary add-user-btn" type="button" @click="openCreateDialog">
          <Plus aria-hidden="true" />
          <span>新增用户</span>
        </button>
      </div>

      <div class="self-note">
        <InfoFilled aria-hidden="true" />
        <span>
          当前登录账号 <strong>{{ currentUsername }}</strong>（{{ currentRoleLabel }}）不能被禁用，也不能修改角色；这两个控件已锁定，避免误操作后失去管理入口。
        </span>
      </div>

      <div v-if="actionError" class="inline-alert" role="alert">
        <WarningFilled aria-hidden="true" />
        <span class="inline-alert__text">{{ actionError }}</span>
        <span class="inline-alert__actions">
          <button
            class="icon-btn"
            type="button"
            aria-label="关闭操作错误提示"
            @click="clearActionError"
          >
            <Close aria-hidden="true" />
          </button>
        </span>
      </div>

      <div
        class="panel users-panel"
        :class="{ 'is-loading': (loading || refreshing) && users.length > 0 }"
      >
        <div
          v-if="(loading || refreshing) && !users.length"
          class="table-skeleton"
          aria-busy="true"
          aria-label="正在读取用户列表"
        >
          <div v-for="n in 5" :key="n" class="skeleton-row">
            <span class="skeleton" style="width: 38px; height: 38px; border-radius: 50%"></span>
            <span class="skeleton" style="width: 106px"></span>
            <span class="skeleton" style="width: 64px"></span>
            <span class="skeleton skeleton--grow"></span>
          </div>
        </div>

        <div v-else-if="!users.length" class="empty-state">
          <div class="empty-state__mark" aria-hidden="true"><User /></div>
          <strong>{{ error ? '暂时读不到用户列表' : '还没有账号记录' }}</strong>
          <p v-if="error">{{ error }}</p>
          <p v-else>点击「新增用户」创建第一个值班或只读账号；系统不会自动创建账号。</p>
          <div class="empty-state__actions">
            <button
              v-if="!error"
              class="btn btn--primary"
              type="button"
              @click="openCreateDialog"
            >
              <Plus aria-hidden="true" />
              新增用户
            </button>
            <button class="btn btn--line" type="button" @click="loadUsers(false)">
              <Refresh aria-hidden="true" />
              重新读取
            </button>
          </div>
        </div>

        <template v-else>
          <div class="table-scroll">
            <table class="users-table">
              <thead>
                <tr>
                  <th scope="col">用户名</th>
                  <th scope="col">角色</th>
                  <th scope="col">状态</th>
                  <th scope="col">最后登录</th>
                  <th scope="col">创建时间</th>
                  <th scope="col" class="actions-head">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="user in users"
                  :key="user.id"
                  :class="{ 'is-self': isSelf(user), 'is-disabled': user.disabled }"
                >
                  <td>
                    <div class="user-cell">
                      <span
                        class="user-avatar"
                        :class="{ 'user-avatar--self': isSelf(user) }"
                        aria-hidden="true"
                        >{{ initials(user.username) }}</span
                      >
                      <div class="user-cell__copy">
                        <div class="user-name-row">
                          <strong>{{ user.username }}</strong>
                          <span v-if="isSelf(user)" class="self-tag">当前账号</span>
                        </div>
                        <span v-if="isSelf(user)" class="self-lock">角色与启用状态已锁定</span>
                        <span v-else class="user-id mono">ID {{ user.id }}</span>
                      </div>
                    </div>
                  </td>
                  <td>
                    <span class="role-badge" :class="roleToneClass(user.role)">
                      {{ roleLabel(user.role) }}
                    </span>
                  </td>
                  <td>
                    <StatusPill
                      :tone="user.disabled ? 'muted' : 'ok'"
                      :label="user.disabled ? '已禁用' : '已启用'"
                    />
                  </td>
                  <td>
                    <span v-if="user.last_login_at" class="mono time-text">
                      {{ formatDateTime(user.last_login_at) }}
                    </span>
                    <span v-else class="never">从未登录</span>
                  </td>
                  <td>
                    <span class="mono time-text created-text">
                      {{ formatDateTime(user.created_at) }}
                    </span>
                  </td>
                  <td class="actions-cell">
                    <div class="row-actions">
                      <button
                        class="row-btn"
                        type="button"
                        :disabled="isSelf(user) || togglingId !== null"
                        :title="isSelf(user) ? '当前登录账号不能修改角色' : `修改 ${user.username} 的角色`"
                        :aria-label="
                          isSelf(user) ? '当前登录账号不能修改角色' : `修改 ${user.username} 的角色`
                        "
                        @click="openRoleDialog(user)"
                      >
                        <EditPen aria-hidden="true" />
                        <span>修改角色</span>
                      </button>
                      <button
                        class="row-btn"
                        type="button"
                        :disabled="togglingId !== null"
                        :title="`重置 ${user.username} 的密码`"
                        :aria-label="`重置 ${user.username} 的密码`"
                        @click="openResetDialog(user)"
                      >
                        <Key aria-hidden="true" />
                        <span>重置密码</span>
                      </button>
                      <button
                        class="row-btn"
                        :class="user.disabled ? 'row-btn--enable' : 'row-btn--danger'"
                        type="button"
                        :disabled="isSelf(user) || togglingId !== null"
                        :title="
                          isSelf(user)
                            ? '当前登录账号不能禁用'
                            : user.disabled
                              ? `启用 ${user.username}`
                              : `禁用 ${user.username}`
                        "
                        :aria-label="
                          isSelf(user)
                            ? '当前登录账号不能禁用'
                            : user.disabled
                              ? `启用 ${user.username}`
                              : `禁用 ${user.username}`
                        "
                        @click="toggleDisabled(user)"
                      >
                        <Refresh
                          v-if="togglingId === user.id"
                          class="spin"
                          aria-hidden="true"
                        />
                        <Lock v-else-if="!user.disabled" aria-hidden="true" />
                        <Unlock v-else aria-hidden="true" />
                        <span>{{
                          togglingId === user.id ? '处理中…' : user.disabled ? '启用' : '禁用'
                        }}</span>
                      </button>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <ul class="user-cards">
            <li
              v-for="user in users"
              :key="user.id"
              class="user-card"
              :class="{ 'is-self': isSelf(user), 'is-disabled': user.disabled }"
            >
              <div class="user-card__head">
                <div class="user-cell">
                  <span
                    class="user-avatar"
                    :class="{ 'user-avatar--self': isSelf(user) }"
                    aria-hidden="true"
                    >{{ initials(user.username) }}</span
                  >
                  <div class="user-cell__copy">
                    <div class="user-name-row">
                      <strong>{{ user.username }}</strong>
                      <span v-if="isSelf(user)" class="self-tag">当前账号</span>
                    </div>
                    <span v-if="isSelf(user)" class="self-lock">角色与启用状态已锁定</span>
                    <span v-else class="user-id mono">ID {{ user.id }}</span>
                  </div>
                </div>
                <StatusPill
                  :tone="user.disabled ? 'muted' : 'ok'"
                  :label="user.disabled ? '已禁用' : '已启用'"
                />
              </div>

              <dl class="user-card__facts">
                <div>
                  <dt>角色</dt>
                  <dd>
                    <span class="role-badge" :class="roleToneClass(user.role)">
                      {{ roleLabel(user.role) }}
                    </span>
                  </dd>
                </div>
                <div>
                  <dt>创建时间</dt>
                  <dd>{{ formatDateTime(user.created_at) }}</dd>
                </div>
                <div class="fact--wide">
                  <dt>最后登录</dt>
                  <dd>
                    <template v-if="user.last_login_at">
                      {{ formatDateTime(user.last_login_at) }}
                    </template>
                    <template v-else>从未登录</template>
                  </dd>
                </div>
              </dl>

              <div class="user-card__actions">
                <button
                  class="row-btn"
                  type="button"
                  :disabled="isSelf(user) || togglingId !== null"
                  :title="isSelf(user) ? '当前登录账号不能修改角色' : `修改 ${user.username} 的角色`"
                  :aria-label="
                    isSelf(user) ? '当前登录账号不能修改角色' : `修改 ${user.username} 的角色`
                  "
                  @click="openRoleDialog(user)"
                >
                  <EditPen aria-hidden="true" />
                  <span>修改角色</span>
                </button>
                <button
                  class="row-btn"
                  type="button"
                  :disabled="togglingId !== null"
                  :title="`重置 ${user.username} 的密码`"
                  :aria-label="`重置 ${user.username} 的密码`"
                  @click="openResetDialog(user)"
                >
                  <Key aria-hidden="true" />
                  <span>重置密码</span>
                </button>
                <button
                  class="row-btn"
                  :class="user.disabled ? 'row-btn--enable' : 'row-btn--danger'"
                  type="button"
                  :disabled="isSelf(user) || togglingId !== null"
                  :title="
                    isSelf(user)
                      ? '当前登录账号不能禁用'
                      : user.disabled
                        ? `启用 ${user.username}`
                        : `禁用 ${user.username}`
                  "
                  :aria-label="
                    isSelf(user)
                      ? '当前登录账号不能禁用'
                      : user.disabled
                        ? `启用 ${user.username}`
                        : `禁用 ${user.username}`
                  "
                  @click="toggleDisabled(user)"
                >
                  <Refresh v-if="togglingId === user.id" class="spin" aria-hidden="true" />
                  <Lock v-else-if="!user.disabled" aria-hidden="true" />
                  <Unlock v-else aria-hidden="true" />
                  <span>{{
                    togglingId === user.id ? '处理中…' : user.disabled ? '启用' : '禁用'
                  }}</span>
                </button>
              </div>
            </li>
          </ul>
        </template>
      </div>
    </section>

    <!-- 新增用户 -->
    <el-dialog
      v-model="createOpen"
      title="新增用户"
      width="min(540px, calc(100vw - 28px))"
      append-to-body
      :close-on-click-modal="false"
      :close-on-press-escape="!createSaving"
      :show-close="!createSaving"
      @closed="onCreateClosed"
    >
      <form class="dialog-form" novalidate @submit.prevent="submitCreate">
        <p class="dialog-lead">
          创建后该账号可立即登录。初始密码只在本次提交时使用，不会回显在列表或写入审计参数。
        </p>

        <div class="dialog-fields">
          <label class="d-field">
            <span class="d-field__label">用户名</span>
            <el-input
              v-model="createForm.username"
              maxlength="32"
              placeholder="3–32 位字母、数字、点、下划线或短横线"
              autocomplete="off"
              :disabled="createSaving"
              aria-label="新用户名"
              @input="createError = ''"
            />
            <span class="d-field__hint">登录名区分大小写，创建后不可修改。</span>
          </label>

          <div class="d-grid">
            <label class="d-field">
              <span class="d-field__label">初始密码</span>
              <el-input
                v-model="createForm.password"
                type="password"
                show-password
                maxlength="128"
                placeholder="至少 10 位，含字母和数字"
                autocomplete="new-password"
                :disabled="createSaving"
                aria-label="初始密码"
                @input="createError = ''"
              />
            </label>
            <label class="d-field">
              <span class="d-field__label">确认初始密码</span>
              <el-input
                v-model="createForm.confirm"
                type="password"
                show-password
                maxlength="128"
                placeholder="再次输入初始密码"
                autocomplete="new-password"
                :disabled="createSaving"
                aria-label="确认初始密码"
                @input="createError = ''"
              />
            </label>
          </div>

          <div class="policy" :class="{ 'is-ok': createPolicyOk }">
            <div class="policy__head">
              <span>密码策略</span>
              <span class="policy__state">{{
                createPolicyOk ? '符合要求' : '至少 10 位，同时包含字母和数字'
              }}</span>
            </div>
            <ul class="policy-list">
              <li
                v-for="item in createChecks"
                :key="item.label"
                :class="{ 'is-ok': item.ok }"
              >
                <span class="policy__mark" aria-hidden="true">
                  <Check v-if="item.ok" />
                </span>
                <span>{{ item.label }}</span>
              </li>
            </ul>
          </div>

          <div class="d-field">
            <span class="d-field__label">角色</span>
            <div class="role-choices" role="radiogroup" aria-label="选择新用户角色">
              <button
                v-for="role in ROLES"
                :key="role.value"
                type="button"
                class="role-choice"
                :class="[`role-choice--${role.tone}`, { 'is-active': createForm.role === role.value }]"
                role="radio"
                :aria-checked="createForm.role === role.value"
                :disabled="createSaving"
                @click="createForm.role = role.value"
              >
                <span class="role-choice__mark" aria-hidden="true">
                  <Check v-if="createForm.role === role.value" />
                </span>
                <span class="role-choice__copy">
                  <strong>{{ role.label }}<small class="mono">{{ role.en }}</small></strong>
                  <span>{{ role.summary }}</span>
                </span>
              </button>
            </div>
          </div>
        </div>

        <div v-if="createError" class="notice notice--bad" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ createError }}</span>
        </div>
      </form>
      <template #footer>
        <div class="dialog-footer">
          <span class="dialog-footer__hint">初始密码不会显示在列表或日志中</span>
          <button
            class="btn btn--line"
            type="button"
            :disabled="createSaving"
            @click="closeCreateDialog"
          >
            取消
          </button>
          <button
            class="btn btn--primary"
            type="button"
            :disabled="createSaving"
            :aria-busy="createSaving"
            @click="submitCreate"
          >
            <Refresh v-if="createSaving" class="spin" aria-hidden="true" />
            <Plus v-else aria-hidden="true" />
            <span>{{ createSaving ? '正在创建…' : '创建用户' }}</span>
          </button>
        </div>
      </template>
    </el-dialog>

    <!-- 修改角色 -->
    <el-dialog
      v-model="roleOpen"
      title="修改角色"
      width="min(500px, calc(100vw - 28px))"
      append-to-body
      :close-on-click-modal="false"
      :close-on-press-escape="!roleSaving"
      :show-close="!roleSaving"
      @closed="onRoleClosed"
    >
      <div v-if="roleTarget" class="dialog-form">
        <p class="dialog-lead">
          为账号 <strong>{{ roleTarget.username }}</strong> 选择新角色。当前角色：
          <span class="role-badge" :class="roleToneClass(roleTarget.role)">
            {{ roleLabel(roleTarget.role) }}
          </span>
        </p>

        <div class="role-choices" role="radiogroup" aria-label="选择新角色">
          <button
            v-for="role in ROLES"
            :key="role.value"
            type="button"
            class="role-choice"
            :class="[`role-choice--${role.tone}`, { 'is-active': roleDraft === role.value }]"
            role="radio"
            :aria-checked="roleDraft === role.value"
            :disabled="roleSaving"
            @click="selectRoleDraft(role.value)"
          >
            <span class="role-choice__mark" aria-hidden="true">
              <Check v-if="roleDraft === role.value" />
            </span>
            <span class="role-choice__copy">
              <strong>{{ role.label }}<small class="mono">{{ role.en }}</small></strong>
              <span>{{ role.summary }}</span>
            </span>
          </button>
        </div>

        <div v-if="rolePromotionWarning" class="notice notice--warn" role="status">
          <WarningFilled aria-hidden="true" />
          <span>管理员拥有全部权限，包括用户、审计与备份管理；请确认这是有意授予。</span>
        </div>

        <div v-if="roleError" class="notice notice--bad" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ roleError }}</span>
        </div>
      </div>
      <template #footer>
        <div class="dialog-footer">
          <button
            class="btn btn--line"
            type="button"
            :disabled="roleSaving"
            @click="closeRoleDialog"
          >
            取消
          </button>
          <button
            class="btn btn--primary"
            type="button"
            :disabled="roleSaving || !roleDirty"
            :aria-busy="roleSaving"
            @click="submitRole"
          >
            <Refresh v-if="roleSaving" class="spin" aria-hidden="true" />
            <Check v-else aria-hidden="true" />
            <span>{{ roleSaving ? '正在保存…' : '保存角色' }}</span>
          </button>
        </div>
      </template>
    </el-dialog>

    <!-- 重置密码 -->
    <el-dialog
      v-model="resetOpen"
      title="重置密码"
      width="min(520px, calc(100vw - 28px))"
      append-to-body
      :close-on-click-modal="false"
      :close-on-press-escape="!resetSaving"
      :show-close="!resetSaving"
      @closed="onResetClosed"
    >
      <form v-if="resetTarget" class="dialog-form" novalidate @submit.prevent="submitReset">
        <p class="dialog-lead">
          为账号 <strong>{{ resetTarget.username }}</strong>（{{ roleLabel(resetTarget.role) }}）设置新密码。
        </p>

        <div v-if="resetSelf" class="notice notice--warn" role="status">
          <WarningFilled aria-hidden="true" />
          <span>
            你正在重置当前登录账号的密码。保存后所有会话（包括当前会话）立即失效，需要使用新密码重新登录。
          </span>
        </div>
        <div v-else class="notice notice--info" role="status">
          <InfoFilled aria-hidden="true" />
          <span>重置后，该账号现有登录会话立即失效，需使用新密码重新登录；不会影响其他账号。</span>
        </div>

        <div class="dialog-fields">
          <label class="d-field">
            <span class="d-field__label">新密码</span>
            <el-input
              v-model="resetForm.password"
              type="password"
              show-password
              maxlength="128"
              placeholder="至少 10 位，含字母和数字"
              autocomplete="new-password"
              :disabled="resetSaving"
              aria-label="新密码"
              @input="resetError = ''"
            />
          </label>
          <label class="d-field">
            <span class="d-field__label">确认新密码</span>
            <el-input
              v-model="resetForm.confirm"
              type="password"
              show-password
              maxlength="128"
              placeholder="再次输入新密码"
              autocomplete="new-password"
              :disabled="resetSaving"
              aria-label="确认新密码"
              @input="resetError = ''"
            />
          </label>

          <div class="policy" :class="{ 'is-ok': resetPolicyOk }">
            <div class="policy__head">
              <span>密码策略</span>
              <span class="policy__state">{{
                resetPolicyOk ? '符合要求' : '至少 10 位，同时包含字母和数字'
              }}</span>
            </div>
            <ul class="policy-list">
              <li
                v-for="item in resetChecks"
                :key="item.label"
                :class="{ 'is-ok': item.ok }"
              >
                <span class="policy__mark" aria-hidden="true">
                  <Check v-if="item.ok" />
                </span>
                <span>{{ item.label }}</span>
              </li>
            </ul>
          </div>
        </div>

        <div v-if="resetError" class="notice notice--bad" role="alert">
          <WarningFilled aria-hidden="true" />
          <span>{{ resetError }}</span>
        </div>
      </form>
      <template #footer>
        <div class="dialog-footer">
          <button
            class="btn btn--line"
            type="button"
            :disabled="resetSaving"
            @click="closeResetDialog"
          >
            取消
          </button>
          <button
            class="btn btn--primary"
            type="button"
            :disabled="resetSaving"
            :aria-busy="resetSaving"
            @click="submitReset"
          >
            <Refresh v-if="resetSaving" class="spin" aria-hidden="true" />
            <Key v-else aria-hidden="true" />
            <span>{{
              resetSaving ? '正在重置…' : resetSelf ? '重置并重新登录' : '确认重置密码'
            }}</span>
          </button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.users-page :deep(.page-head__tools .fresh) {
  display: none;
}

.kicker {
  margin: 0 0 5px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.12em;
}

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
  line-height: 1.55;
}

.inline-alert > svg {
  width: 15px;
  height: 15px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.inline-alert__text {
  min-width: 0;
  overflow-wrap: anywhere;
}

.inline-alert__actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: 0 0 auto;
  margin-left: auto;
}

.inline-alert .text-link {
  padding: 0;
  color: var(--amber-deep);
  background: transparent;
  border: 0;
  cursor: pointer;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.icon-btn {
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  flex: 0 0 auto;
  padding: 0;
  color: currentColor;
  background: transparent;
  border: 0;
  border-radius: 3px;
  cursor: pointer;
}

.icon-btn:hover {
  background: rgba(11, 36, 43, 0.07);
}

.icon-btn svg {
  width: 13px;
  height: 13px;
}

/* Role guide */
.role-guide {
  margin-bottom: 24px;
}

.role-guide__head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 14px;
  margin-bottom: 12px;
}

.role-guide__head h2 {
  margin: 0;
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.005em;
}

.role-guide__hint {
  margin: 0;
  color: var(--muted);
  font-size: 11.5px;
}

.role-guide__hint strong {
  color: var(--text);
  font-weight: 600;
}

.role-guide__dot {
  margin: 0 5px;
  color: var(--muted-2);
}

.role-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}

.role-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 15px 16px 14px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-top: 2px solid var(--line-strong);
  border-radius: 5px;
}

.role-card--amber {
  border-top-color: var(--amber);
}

.role-card--aqua {
  border-top-color: var(--aqua);
}

.role-card--muted {
  border-top-color: var(--muted-2);
}

.role-card.is-current {
  background: linear-gradient(180deg, #fcfdfb, #f5f9f5);
  box-shadow: 0 6px 16px rgba(11, 36, 43, 0.05);
}

.role-card__head {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 9px;
}

.role-card__icon {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  flex: 0 0 auto;
  border-radius: 5px;
}

.role-card__icon svg {
  width: 17px;
  height: 17px;
}

.role-card--amber .role-card__icon {
  color: var(--amber-deep);
  background: var(--amber-soft);
}

.role-card--aqua .role-card__icon {
  color: #146f66;
  background: var(--aqua-soft);
}

.role-card--muted .role-card__icon {
  color: var(--muted);
  background: #e7efec;
}

.role-card__title {
  flex: 1;
  min-width: 0;
}

.role-card__title h3 {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
  margin: 0;
  font-family: var(--font-display);
  font-size: 16px;
  font-weight: 700;
  line-height: 1.3;
}

.role-card__en {
  display: block;
  margin-top: 1px;
  color: var(--muted-2);
  font-size: 9px;
  letter-spacing: 0.04em;
}

.role-card__current {
  padding: 1px 5px;
  color: var(--ink);
  background: var(--amber);
  border-radius: 2px;
  font-family: var(--font-body);
  font-size: 8.5px;
  font-weight: 600;
  letter-spacing: 0;
}

.role-card__tag {
  flex: 0 0 auto;
  padding: 2px 7px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 999px;
  font-size: 9px;
  font-weight: 600;
  white-space: nowrap;
}

.role-card--amber .role-card__tag {
  color: var(--amber-deep);
  background: var(--amber-soft);
  border-color: rgba(184, 116, 16, 0.18);
}

.role-card--aqua .role-card__tag {
  color: #146f66;
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.18);
}

.role-card__desc {
  margin: 0 0 9px;
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.65;
}

.role-card__list {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.role-card__list li {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  color: var(--text);
  font-size: 11px;
  line-height: 1.55;
}

.role-card__list li > svg {
  width: 12px;
  height: 12px;
  flex: 0 0 auto;
  margin-top: 3px;
  color: var(--muted);
}

.role-card--amber .role-card__list li > svg {
  color: var(--amber-deep);
}

.role-card--aqua .role-card__list li > svg {
  color: var(--aqua);
}

.role-card__limit {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  margin: auto 0 0;
  padding-top: 10px;
  color: var(--muted);
  border-top: 1px dashed #dbe5df;
  font-size: 10px;
  line-height: 1.55;
}

.role-card__limit > svg {
  width: 12px;
  height: 12px;
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--muted-2);
}

/* Accounts */
.accounts-section {
  min-width: 0;
}

.accounts-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 9px 14px;
  margin-bottom: 11px;
}

.accounts-head h2 {
  margin: 0 0 3px;
  font-family: var(--font-display);
  font-size: 20px;
  font-weight: 700;
  letter-spacing: 0.005em;
}

.accounts-head__sub {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}

.add-user-btn {
  height: 38px;
  padding: 0 15px;
}

.self-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 12px;
  padding: 9px 11px;
  color: var(--ink-2);
  background: #e9f1ed;
  border: 1px solid var(--line);
  border-radius: 3px;
  font-size: 11.5px;
  line-height: 1.6;
}

.self-note > svg {
  width: 14px;
  height: 14px;
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--aqua);
}

.self-note strong {
  font-weight: 600;
}

.users-panel {
  position: relative;
  overflow: hidden;
}

.users-panel.is-loading::before {
  content: '';
  position: absolute;
  z-index: 3;
  top: 0;
  left: 0;
  width: 35%;
  height: 2px;
  background: var(--amber);
  animation: users-progress 1s ease-in-out infinite;
}

@keyframes users-progress {
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(400%);
  }
}

.table-scroll {
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
}

.users-table {
  width: 100%;
  min-width: 930px;
  border-collapse: collapse;
  text-align: left;
  font-size: 12px;
}

.users-table th {
  padding: 11px 12px;
  color: var(--muted);
  background: var(--surface-2);
  border-bottom: 1px solid var(--line);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.025em;
  white-space: nowrap;
}

.users-table th:first-child {
  padding-left: 20px;
}

.users-table th:last-child {
  padding-right: 16px;
}

.users-table td {
  padding: 12px;
  border-bottom: 1px solid #e3eae5;
  vertical-align: middle;
}

.users-table tbody tr:last-child td {
  border-bottom: 0;
}

.users-table tbody tr:hover td {
  background: #f6f9f5;
}

.users-table tbody tr.is-self td {
  background: #fffdf6;
}

.users-table tbody tr.is-self td:first-child {
  box-shadow: inset 2px 0 0 var(--amber);
}

.users-table tbody tr.is-self:hover td {
  background: #fdf8ec;
}

.users-table tbody tr.is-disabled td {
  background: #fafbfa;
}

.users-table tbody tr.is-disabled:hover td {
  background: #f5f7f4;
}

.actions-head {
  text-align: right;
  padding-right: 16px !important;
}

.actions-cell {
  padding-top: 8px !important;
  padding-bottom: 8px !important;
  padding-right: 16px !important;
}

.user-cell {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}

.user-avatar {
  display: grid;
  place-items: center;
  width: 33px;
  height: 33px;
  flex: 0 0 auto;
  color: var(--ink-2);
  background: #e7efec;
  border: 1px solid var(--line);
  border-radius: 50%;
  font-family: var(--font-display);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.03em;
}

.user-avatar--self {
  color: var(--amber-deep);
  background: var(--amber-soft);
  border-color: rgba(184, 116, 16, 0.2);
}

.user-cell__copy {
  min-width: 0;
}

.user-name-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 5px;
}

.user-name-row strong {
  color: var(--text);
  font-size: 12.5px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.self-tag {
  padding: 1px 6px;
  color: var(--amber-deep);
  background: var(--amber-soft);
  border: 1px solid rgba(184, 116, 16, 0.18);
  border-radius: 2px;
  font-size: 9px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
}

.self-lock {
  display: block;
  margin-top: 2px;
  color: var(--amber-deep);
  font-size: 9.5px;
  line-height: 1.5;
}

.user-id {
  display: block;
  margin-top: 2px;
  color: var(--muted-2);
  font-size: 9px;
  letter-spacing: 0.02em;
}

.role-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border: 1px solid transparent;
  border-radius: 2px;
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.5;
  white-space: nowrap;
}

.role-badge::before {
  content: '';
  width: 5px;
  height: 5px;
  flex: 0 0 auto;
  background: currentColor;
  border-radius: 50%;
}

.role-badge--amber {
  color: #8b5a0c;
  background: var(--amber-soft);
  border-color: rgba(184, 116, 16, 0.2);
}

.role-badge--aqua {
  color: #146f66;
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.18);
}

.role-badge--muted {
  color: var(--muted);
  background: #eef2ee;
  border-color: var(--line);
}

.time-text {
  color: var(--text);
  font-size: 10.5px;
  white-space: nowrap;
}

.created-text {
  color: var(--muted);
  font-size: 10px;
}

.never {
  color: var(--muted-2);
  font-size: 10.5px;
  white-space: nowrap;
}

.row-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 2px;
}

.row-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  height: 29px;
  padding: 0 7px;
  color: var(--aqua);
  background: transparent;
  border: 1px solid transparent;
  border-radius: 3px;
  font-family: inherit;
  font-size: 11.5px;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
}

.row-btn svg {
  width: 12px;
  height: 12px;
  flex: 0 0 auto;
}

.row-btn:hover:not(:disabled) {
  background: var(--aqua-soft);
  border-color: rgba(36, 142, 133, 0.26);
}

.row-btn--danger {
  color: #a43a2a;
}

.row-btn--danger:hover:not(:disabled) {
  background: var(--coral-soft);
  border-color: rgba(216, 90, 70, 0.26);
}

.row-btn--enable {
  color: #146f66;
}

.row-btn:disabled {
  opacity: 0.36;
  cursor: not-allowed;
}

.table-skeleton {
  padding: 6px 20px;
}

.skeleton-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 14px;
  min-height: 58px;
  padding: 12px 0;
  border-bottom: 1px solid #e8eee9;
}

.skeleton-row:last-child {
  border-bottom: 0;
}

.skeleton-row .skeleton {
  height: 10px;
}

.skeleton--grow {
  flex: 1 1 120px;
}

.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 48px 24px 52px;
  text-align: center;
}

.empty-state__mark {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  margin-bottom: 14px;
  color: var(--muted);
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 50%;
}

.empty-state__mark svg {
  width: 19px;
  height: 19px;
}

.empty-state strong {
  color: var(--text);
  font-family: var(--font-display);
  font-size: 17px;
  font-weight: 600;
}

.empty-state p {
  max-width: 32em;
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.empty-state__actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 17px;
}

/* Mobile user cards */
.user-cards {
  display: none;
  flex-direction: column;
  gap: 10px;
  margin: 0;
  padding: 12px;
  list-style: none;
}

.user-card {
  min-width: 0;
  padding: 12px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 5px;
}

.user-card.is-self {
  background: #fffdf7;
  border-color: rgba(240, 163, 46, 0.5);
  box-shadow: inset 2px 0 0 var(--amber);
}

.user-card.is-disabled {
  background: #fafbfa;
}

.user-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.user-card__head .user-cell {
  flex: 1;
}

.user-card__facts {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 12px;
  margin: 10px 0;
  padding: 10px 0;
  border-top: 1px dashed #dbe5df;
  border-bottom: 1px dashed #dbe5df;
}

.user-card__facts > div {
  min-width: 0;
}

.user-card__facts .fact--wide {
  grid-column: 1 / -1;
}

.user-card__facts dt {
  margin-bottom: 2px;
  color: var(--muted);
  font-size: 9.5px;
}

.user-card__facts dd {
  margin: 0;
  color: var(--text);
  font-size: 11px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.user-card__actions {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 5px;
}

.user-card__actions .row-btn {
  height: 34px;
  padding: 0 4px;
  background: var(--surface-2);
  border-color: var(--line);
}

.user-card__actions .row-btn:hover:not(:disabled) {
  background: var(--aqua-soft);
}

/* Dialogs */
.dialog-form {
  display: flex;
  flex-direction: column;
  gap: 13px;
}

.dialog-lead {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.dialog-lead strong {
  color: var(--text);
  font-weight: 600;
}

.dialog-fields {
  display: flex;
  flex-direction: column;
  gap: 13px;
}

.d-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 11px;
}

.d-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.d-field__label {
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.d-field__hint {
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.55;
}

.d-field :deep(.el-input__wrapper) {
  min-height: 40px;
  background: var(--surface-2);
  box-shadow: 0 0 0 1px transparent inset;
}

.d-field :deep(.el-input__wrapper.is-focus) {
  background: var(--surface);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.d-field :deep(.el-input.is-disabled .el-input__wrapper) {
  background: #eef2ee;
  box-shadow: 0 0 0 1px var(--line) inset;
}

.policy {
  padding: 9px 11px 10px;
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: 4px;
  transition:
    background 0.18s ease,
    border-color 0.18s ease;
}

.policy.is-ok {
  background: #f0f8f5;
  border-color: rgba(36, 142, 133, 0.28);
}

.policy__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 7px;
  color: var(--text);
  font-size: 11px;
  font-weight: 600;
}

.policy__state {
  color: var(--muted);
  font-size: 10px;
  font-weight: 500;
}

.policy.is-ok .policy__state {
  color: #146f66;
}

.policy-list {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.policy-list li {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.5;
}

.policy-list li.is-ok {
  color: var(--text);
}

.policy__mark {
  display: grid;
  place-items: center;
  width: 13px;
  height: 13px;
  flex: 0 0 auto;
  margin-top: 1px;
  color: transparent;
  background: var(--surface);
  border: 1px solid var(--line-strong);
  border-radius: 50%;
}

.policy__mark svg {
  width: 8px;
  height: 8px;
}

.policy-list li.is-ok .policy__mark {
  color: #ffffff;
  background: var(--aqua);
  border-color: var(--aqua);
}

.role-choices {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.role-choice {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  width: 100%;
  padding: 9px 10px;
  color: var(--text);
  text-align: left;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 4px;
  font-family: inherit;
  cursor: pointer;
  transition:
    border-color 0.15s ease,
    background 0.15s ease,
    box-shadow 0.15s ease;
}

.role-choice:hover:not(:disabled) {
  border-color: var(--line-strong);
}

.role-choice.is-active {
  background: #f3faf8;
  border-color: var(--aqua);
  box-shadow: 0 0 0 1px var(--aqua) inset;
}

.role-choice--amber.is-active {
  background: #fdf9f1;
  border-color: var(--amber-deep);
  box-shadow: 0 0 0 1px var(--amber-deep) inset;
}

.role-choice--muted.is-active {
  background: #f5f7f5;
  border-color: var(--ink-2);
  box-shadow: 0 0 0 1px var(--ink-2) inset;
}

.role-choice:disabled {
  opacity: 0.6;
  cursor: default;
}

.role-choice__mark {
  display: grid;
  place-items: center;
  width: 16px;
  height: 16px;
  flex: 0 0 auto;
  margin-top: 2px;
  color: transparent;
  background: var(--surface);
  border: 1px solid var(--line-strong);
  border-radius: 50%;
}

.role-choice__mark svg {
  width: 9px;
  height: 9px;
}

.role-choice.is-active .role-choice__mark {
  color: #ffffff;
  background: var(--aqua);
  border-color: var(--aqua);
}

.role-choice--amber.is-active .role-choice__mark {
  color: var(--ink);
  background: var(--amber);
  border-color: var(--amber);
}

.role-choice--muted.is-active .role-choice__mark {
  background: var(--ink-2);
  border-color: var(--ink-2);
}

.role-choice__copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.role-choice__copy strong {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  line-height: 1.4;
}

.role-choice__copy small {
  color: var(--muted);
  font-family: var(--font-mono);
  font-size: 9px;
  font-weight: 400;
  letter-spacing: 0.02em;
}

.role-choice__copy > span {
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.55;
}

.notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 11px;
  border-radius: 3px;
  font-size: 11.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.notice > svg {
  width: 14px;
  height: 14px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.notice--bad {
  color: #8e3c2e;
  background: var(--coral-soft);
  border: 1px solid rgba(216, 90, 70, 0.2);
}

.notice--warn {
  color: #844f0b;
  background: var(--amber-soft);
  border: 1px solid rgba(184, 116, 16, 0.22);
}

.notice--info {
  color: var(--ink-2);
  background: #e9f1ed;
  border: 1px solid var(--line);
}

.dialog-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
}

.dialog-footer__hint {
  margin-right: auto;
  color: var(--muted);
  font-size: 10px;
}

@media (max-width: 960px) {
  .role-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .table-scroll {
    display: none;
  }

  .user-cards {
    display: flex;
  }

  .role-grid {
    grid-template-columns: 1fr;
  }

  .accounts-head {
    align-items: stretch;
    flex-direction: column;
  }

  .add-user-btn {
    width: 100%;
  }

  .empty-state {
    padding: 36px 16px 40px;
  }

  .empty-state__actions {
    width: 100%;
    flex-direction: column;
  }

  .empty-state__actions .btn {
    width: 100%;
  }

  .table-skeleton {
    padding: 6px 14px;
  }
}

@media (max-width: 520px) {
  .role-card {
    padding: 13px 13px 12px;
  }

  .role-card__head {
    flex-wrap: wrap;
  }

  .d-grid {
    grid-template-columns: 1fr;
  }

  .policy-list {
    grid-template-columns: 1fr;
  }

  .dialog-footer__hint {
    flex: 1 0 100%;
  }

  .dialog-footer .btn {
    flex: 1;
  }
}
</style>
