import { createRouter, createWebHistory } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { title: '登录' },
    },
    {
      path: '/',
      component: () => import('@/components/AppShell.vue'),
      meta: { requiresAuth: true },
      children: [
        {
          path: '',
          name: 'overview',
          component: () => import('@/views/OverviewView.vue'),
          meta: { title: '总览' },
        },
        {
          path: 'boards',
          name: 'boards',
          component: () => import('@/views/BoardsView.vue'),
          meta: { title: '机框与端口' },
        },
        {
          path: 'onus',
          name: 'onus',
          component: () => import('@/views/OnusView.vue'),
          meta: { title: 'ONU 列表' },
        },
        {
          path: 'onu-management',
          name: 'onu-management',
          component: () => import('@/views/OnuManagementView.vue'),
          meta: { title: 'ONU 管理', roles: ['admin', 'operator'] },
        },
        {
          path: 'settings',
          name: 'settings',
          component: () => import('@/views/SettingsView.vue'),
          meta: { title: '轮询设置' },
        },
        {
          path: 'trends',
          name: 'trends',
          component: () => import('@/views/TrendsView.vue'),
          meta: { title: '历史趋势' },
        },
        {
          path: 'alerts',
          name: 'alerts',
          component: () => import('@/views/AlertsView.vue'),
          meta: { title: '告警中心' },
        },
        {
          path: 'reports',
          name: 'reports',
          component: () => import('@/views/ReportsView.vue'),
          meta: { title: '报表与备份', roles: ['admin', 'operator'] },
        },
        {
          path: 'admin/users',
          name: 'admin-users',
          component: () => import('@/views/UsersView.vue'),
          meta: { title: '用户与权限', roles: ['admin'] },
        },
        {
          path: 'admin/audit',
          name: 'admin-audit',
          component: () => import('@/views/AuditView.vue'),
          meta: { title: '审计日志', roles: ['admin'] },
        },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.ready) await auth.restore()
  if (to.meta.requiresAuth && !auth.user) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if (to.name === 'login' && auth.user) {
    const redirect = typeof to.query.redirect === 'string' && to.query.redirect.startsWith('/')
      ? to.query.redirect
      : '/'
    return redirect
  }
  const roles = to.meta.roles as string[] | undefined
  if (auth.user && roles && !roles.includes(auth.user.role)) {
    return { name: 'overview' }
  }
  return true
})

router.afterEach((to) => {
  const title = typeof to.meta.title === 'string' ? to.meta.title : ''
  document.title = title ? `${title} · 光链路监控` : '光链路监控 · MA5608T'
})

export default router
