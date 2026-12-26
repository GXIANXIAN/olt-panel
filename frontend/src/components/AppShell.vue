<script setup lang="ts">
import { computed, type Component } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import {
  Bell,
  Connection,
  Cpu,
  DataLine,
  Document,
  Odometer,
  Operation,
  Setting,
  SwitchButton,
  Tickets,
  UserFilled,
} from '@element-plus/icons-vue'

import BrandMark from '@/components/BrandMark.vue'
import { useAuthStore } from '@/stores/auth'
import { roleLabel } from '@/lib/status'

interface NavItem {
  to: string
  label: string
  short: string
  icon: Component
  roles?: string[]
}

const navItems: NavItem[] = [
  { to: '/', label: '总览', short: '运行概况', icon: Odometer },
  { to: '/trends', label: '历史趋势', short: '资源 / 光功率', icon: DataLine },
  { to: '/alerts', label: '告警中心', short: '告警 / 规则 / 通知', icon: Bell },
  { to: '/boards', label: '机框与端口', short: '单板 / PON', icon: Cpu },
  { to: '/onus', label: 'ONU 列表', short: '光功率 / 状态', icon: Connection },
  { to: '/onu-management', label: 'ONU 管理', short: '描述 / 复位 / 启停', icon: Operation, roles: ['admin', 'operator'] },
  { to: '/reports', label: '报表与备份', short: 'xlsx / 日报', icon: Document, roles: ['admin', 'operator'] },
  { to: '/settings', label: '轮询设置', short: '目标地址 / community', icon: Setting },
  { to: '/admin/users', label: '用户与权限', short: '账号 / 角色', icon: UserFilled, roles: ['admin'] },
  { to: '/admin/audit', label: '审计日志', short: '操作追溯', icon: Tickets, roles: ['admin'] },
]

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const initials = computed(() => (auth.user?.username ?? 'op').slice(0, 2).toUpperCase())
const visibleNavItems = computed(() =>
  navItems.filter((item) => !item.roles || (auth.user?.role ? item.roles.includes(auth.user.role) : false)),
)

function isActive(to: string) {
  return to === '/' ? route.path === '/' : route.path.startsWith(to)
}

async function handleLogout() {
  await auth.signOut()
  await router.replace({ name: 'login' })
}
</script>

<template>
  <div class="shell">
    <aside class="rail">
      <div class="rail__top">
        <RouterLink to="/" class="brand" aria-label="光链 · 返回总览">
          <span class="brand__mark"><BrandMark /></span>
          <span class="brand__word">
            <span class="brand__cn">光链</span>
            <span class="brand__en">LINE DESK</span>
          </span>
        </RouterLink>
        <p class="rail__caption">MA5608T 光链路监控</p>
      </div>

      <nav class="nav" aria-label="主导航">
        <RouterLink
          v-for="item in visibleNavItems"
          :key="item.to"
          :to="item.to"
          class="nav__link"
          :class="{ 'nav__link--active': isActive(item.to) }"
          :aria-current="isActive(item.to) ? 'page' : undefined"
        >
          <component :is="item.icon" class="nav__icon" />
          <span class="nav__copy">
            <span class="nav__label">{{ item.label }}</span>
            <span class="nav__short">{{ item.short }}</span>
          </span>
        </RouterLink>
      </nav>

      <div class="rail__bottom">
        <div class="readonly">
          <span class="live-dot" aria-hidden="true"></span>
          <span>监控只读 · 受控写可暂停</span>
        </div>
        <div class="operator">
          <span class="operator__avatar" aria-hidden="true">{{ initials }}</span>
          <span class="operator__meta">
            <span class="operator__name">{{ auth.user?.username ?? 'operator' }}</span>
            <span class="operator__role">{{ roleLabel(auth.user?.role) }}</span>
          </span>
          <button
            class="operator__out"
            type="button"
            aria-label="退出登录"
            title="退出登录"
            @click="handleLogout"
          >
            <SwitchButton />
          </button>
        </div>
        <p class="rail__note">LAN ONLY · MA5608T</p>
      </div>
    </aside>

    <div class="shell__main">
      <RouterView />
    </div>
  </div>
</template>

<style scoped>
.shell {
  display: grid;
  grid-template-columns: 226px minmax(0, 1fr);
  min-height: 100vh;
}

.rail {
  position: sticky;
  top: 0;
  align-self: start;
  display: flex;
  flex-direction: column;
  height: 100vh;
  padding: 28px 18px 20px;
  overflow: hidden;
  color: #edf4ee;
  background:
    radial-gradient(circle at 5% 0%, rgba(122, 223, 209, 0.16), transparent 38%),
    radial-gradient(circle at 100% 100%, rgba(240, 163, 46, 0.11), transparent 42%),
    var(--ink);
}

.rail::before {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image: repeating-linear-gradient(
    112deg,
    transparent 0,
    transparent 44px,
    rgba(255, 255, 255, 0.025) 44px,
    rgba(255, 255, 255, 0.025) 45px
  );
}

.rail > * {
  position: relative;
  z-index: 1;
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 11px;
  width: fit-content;
}

.brand__mark {
  display: block;
  width: 38px;
  height: 38px;
}

.brand__word {
  display: flex;
  flex-direction: column;
  line-height: 1;
}

.brand__cn {
  font-family: var(--font-display);
  font-size: 24px;
  font-weight: 700;
  letter-spacing: 0.14em;
  color: #f6faf5;
}

.brand__en {
  margin-top: 5px;
  color: rgba(237, 244, 238, 0.45);
  font-family: var(--font-display);
  font-size: 9px;
  font-weight: 500;
  letter-spacing: 0.2em;
}

.rail__caption {
  margin: 16px 0 0;
  padding-top: 14px;
  border-top: 1px solid rgba(255, 255, 255, 0.11);
  color: rgba(237, 244, 238, 0.52);
  font-size: 11.5px;
  letter-spacing: 0.03em;
}

.nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 30px;
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding-right: 2px;
}

.nav__link {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 9px 10px;
  color: rgba(237, 244, 238, 0.68);
  border-left: 2px solid transparent;
  border-radius: 2px;
}

.nav__link:hover {
  color: #f5faf6;
  background: rgba(255, 255, 255, 0.055);
}

.nav__link--active {
  color: #fffaf1;
  background: rgba(240, 163, 46, 0.12);
  border-left-color: var(--amber);
}

.nav__icon {
  width: 17px;
  height: 17px;
  flex: 0 0 auto;
  opacity: 0.8;
}

.nav__link--active .nav__icon {
  color: var(--amber);
  opacity: 1;
}

.nav__copy {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.nav__label {
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.25;
}

.nav__short {
  color: rgba(237, 244, 238, 0.39);
  font-size: 10px;
  letter-spacing: 0.04em;
}

.nav__link--active .nav__short {
  color: rgba(255, 250, 241, 0.54);
}

.rail__bottom {
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.readonly {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 10px;
  border: 1px solid rgba(255, 255, 255, 0.11);
  border-radius: 3px;
  color: rgba(237, 244, 238, 0.58);
  font-size: 10.5px;
  letter-spacing: 0.01em;
}

.operator {
  display: flex;
  align-items: center;
  gap: 9px;
  padding-top: 12px;
  border-top: 1px solid rgba(255, 255, 255, 0.11);
}

.operator__avatar {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: rgba(240, 163, 46, 0.16);
  color: var(--amber);
  font-family: var(--font-display);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.03em;
}

.operator__meta {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.3;
}

.operator__name {
  overflow: hidden;
  color: rgba(247, 251, 247, 0.92);
  font-size: 12px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.operator__role {
  color: rgba(237, 244, 238, 0.42);
  font-size: 10px;
}

.operator__out {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  margin-left: auto;
  padding: 0;
  color: rgba(237, 244, 238, 0.6);
  background: transparent;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 3px;
  cursor: pointer;
}

.operator__out:hover {
  color: var(--amber);
  border-color: rgba(240, 163, 46, 0.55);
}

.operator__out svg {
  width: 14px;
  height: 14px;
}

.rail__note {
  margin: 0;
  color: rgba(237, 244, 238, 0.24);
  font-family: var(--font-display);
  font-size: 9px;
  letter-spacing: 0.15em;
}

.shell__main {
  min-width: 0;
}

@media (max-width: 960px) {
  .shell {
    display: block;
  }
  .rail {
    position: sticky;
    top: 0;
    z-index: 30;
    flex-direction: row;
    align-items: center;
    gap: 14px;
    width: 100%;
    height: auto;
    padding: 10px 16px;
  }
  .rail::before {
    display: none;
  }
  .rail__top {
    flex: 0 0 auto;
  }
  .rail__caption {
    display: none;
  }
  .brand__mark {
    width: 30px;
    height: 30px;
  }
  .brand__cn {
    font-size: 19px;
  }
  .brand__en {
    font-size: 8px;
  }
  .nav {
    flex: 1;
    flex-direction: row;
    gap: 2px;
    margin: 0;
    overflow-x: auto;
  }
  .nav__link {
    gap: 6px;
    padding: 8px 8px;
    border-left: 0;
    border-bottom: 2px solid transparent;
    white-space: nowrap;
  }
  .nav__link--active {
    border-bottom-color: var(--amber);
    background: transparent;
  }
  .nav__short {
    display: none;
  }
  .nav__label {
    font-size: 12px;
  }
  .nav__icon {
    width: 14px;
    height: 14px;
  }
  .rail__bottom {
    flex: 0 0 auto;
    flex-direction: row;
    align-items: center;
    gap: 8px;
    margin: 0;
  }
  .readonly,
  .rail__note,
  .operator__meta {
    display: none;
  }
  .operator {
    padding: 0;
    border: 0;
  }
  .operator__avatar {
    width: 27px;
    height: 27px;
  }
}

@media (max-width: 560px) {
  .rail {
    padding: 9px 10px;
    gap: 6px;
  }
  .brand__word {
    display: none;
  }
  .nav__link {
    padding: 7px 6px;
  }
  .nav__icon {
    display: none;
  }
  .operator__avatar {
    display: none;
  }
}
</style>
