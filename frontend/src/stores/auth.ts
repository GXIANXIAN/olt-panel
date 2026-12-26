import { defineStore } from 'pinia'
import { ref } from 'vue'

import * as api from '@/api'
import { ApiError, setCsrfToken } from '@/api'
import type { User } from '@/api/types'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const csrfToken = ref<string | null>(null)
  const ready = ref(false)
  const loading = ref(false)

  let restorePromise: Promise<void> | null = null

  async function restore() {
    if (ready.value) return
    if (!restorePromise) {
      restorePromise = (async () => {
        try {
          const data = await api.fetchMe()
          user.value = data.user
          csrfToken.value = data.csrf_token
          setCsrfToken(data.csrf_token)
        } catch (error) {
          user.value = null
          csrfToken.value = null
          setCsrfToken(null)
          if (!(error instanceof ApiError)) {
            // Keep the login screen usable if the API is temporarily unreachable.
          }
        } finally {
          ready.value = true
        }
      })().finally(() => {
        restorePromise = null
      })
    }
    await restorePromise
  }

  async function signIn(username: string, password: string) {
    loading.value = true
    try {
      const data = await api.login(username, password)
      user.value = data.user
      csrfToken.value = data.csrf_token
      setCsrfToken(data.csrf_token)
      ready.value = true
      return data.user
    } finally {
      loading.value = false
    }
  }

  async function signOut() {
    try {
      await api.logout()
    } catch {
      // Local logout still wins if the session already expired.
    } finally {
      user.value = null
      csrfToken.value = null
      setCsrfToken(null)
    }
  }

  function clear() {
    user.value = null
    csrfToken.value = null
    setCsrfToken(null)
  }

  return { user, csrfToken, ready, loading, restore, signIn, signOut, clear }
})
