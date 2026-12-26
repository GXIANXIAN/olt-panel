<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowRight, Lock, User, WarningFilled } from '@element-plus/icons-vue'

import BrandMark from '@/components/BrandMark.vue'
import { errorText } from '@/api'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

const form = reactive({ username: '', password: '' })
const error = ref('')
const submitting = ref(false)

function safeRedirect(): string {
  const redirect = route.query.redirect
  if (typeof redirect === 'string' && redirect.startsWith('/') && !redirect.startsWith('//')) {
    return redirect
  }
  return '/'
}

async function submit() {
  if (submitting.value) return
  if (!form.username.trim()) {
    error.value = '请输入账号'
    return
  }
  if (!form.password) {
    error.value = '请输入密码'
    return
  }
  submitting.value = true
  error.value = ''
  try {
    await auth.signIn(form.username.trim(), form.password)
    await router.replace(safeRedirect())
  } catch (err) {
    error.value = errorText(err)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="login">
    <section class="login__hero" aria-label="MA5608T 光链路监控">
      <svg class="trace" viewBox="0 0 900 620" aria-hidden="true">
        <path d="M-30 380C180 380 220 170 450 170H960" />
        <path d="M-30 430C220 430 270 300 490 300H960" />
        <path d="M-30 480C230 480 300 500 520 500H960" />
        <path d="M-30 530C240 530 300 610 540 610H960" />
        <circle cx="450" cy="170" r="4" />
        <circle cx="490" cy="300" r="4" />
        <circle cx="520" cy="500" r="4" />
        <circle cx="540" cy="610" r="4" />
      </svg>

      <div class="hero__top">
        <span class="hero__brandmark"><BrandMark /></span>
        <span class="hero__brandline">光链 <i></i> LINE DESK</span>
      </div>

      <div class="hero__body">
        <p class="hero__overline">华为接入网 · 光线路终端</p>
        <h1>MA5608T</h1>
        <p class="hero__statement">把每一条光链路，<br />放在同一张仪表盘上。</p>
        <p class="hero__desc">
          以只读观察设备、单板、PON 口与 ONU 的在线状态、光功率和距离；ONU 管理的受控写操作需经预览、确认与回读校验。
        </p>
      </div>

      <div class="hero__foot">
        <span class="hero__foot-item"><i class="live-dot"></i>只读监控为主</span>
        <span class="hero__foot-item">仅限局域网</span>
        <span class="hero__foot-item">15 秒轮询</span>
      </div>
    </section>

    <section class="login__panel">
      <div class="login__box">
        <p class="login__eyebrow">MA5608T / 光链路监控</p>
        <h2>登录监控台</h2>
        <p class="login__lead">
        使用管理员分配的账号进入。默认对 OLT 只读；受控 ONU 管理写入需显式启用，并受独立读写 community、预览/确认与审计约束。
        </p>

        <form class="login__form" novalidate @submit.prevent="submit">
          <label class="field">
            <span class="field__label">账号</span>
            <el-input
              v-model="form.username"
              size="large"
              autocomplete="username"
              placeholder="输入账号"
              aria-label="账号"
              :prefix-icon="User"
            />
          </label>

          <label class="field">
            <span class="field__label">密码</span>
            <el-input
              v-model="form.password"
              type="password"
              show-password
              size="large"
              autocomplete="current-password"
              placeholder="输入密码"
              aria-label="密码"
              :prefix-icon="Lock"
            />
          </label>

          <p v-if="error" class="login__error" role="alert">
            <WarningFilled aria-hidden="true" />
            <span>{{ error }}</span>
          </p>

          <button class="btn btn--primary login__submit" type="submit" :disabled="submitting">
            <span>{{ submitting ? '正在验证…' : '进入监控台' }}</span>
            <ArrowRight v-if="!submitting" aria-hidden="true" />
          </button>
        </form>

        <div class="login__meta">
          <span class="login__meta-item"><i class="login__meta-dot"></i>受控写需确认</span>
          <span>局域网访问</span>
          <span>会话 12 小时</span>
        </div>
      </div>
      <p class="login__copy">MA5608T · Optical Line Monitoring</p>
    </section>
  </div>
</template>

<style scoped>
.login {
  display: grid;
  grid-template-columns: minmax(0, 1.16fr) minmax(430px, 0.84fr);
  min-height: 100vh;
  background: var(--canvas);
}

.login__hero {
  position: relative;
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  padding: 42px 54px 36px;
  overflow: hidden;
  color: #eef5ef;
  background:
    radial-gradient(circle at 82% 16%, rgba(122, 223, 209, 0.17), transparent 36%),
    radial-gradient(circle at 9% 94%, rgba(240, 163, 46, 0.15), transparent 33%),
    var(--ink);
}

.login__hero::before {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  background-image: repeating-linear-gradient(
    114deg,
    transparent 0,
    transparent 77px,
    rgba(255, 255, 255, 0.03) 77px,
    rgba(255, 255, 255, 0.03) 78px
  );
}

.login__hero::after {
  content: '';
  position: absolute;
  right: 9%;
  bottom: 16%;
  width: 280px;
  height: 280px;
  border: 1px solid rgba(122, 223, 209, 0.11);
  border-radius: 50%;
  box-shadow:
    0 0 0 44px rgba(122, 223, 209, 0.035),
    0 0 0 88px rgba(122, 223, 209, 0.02);
  pointer-events: none;
}

.trace {
  position: absolute;
  inset: auto -4% 0 -4%;
  width: 108%;
  height: 70%;
  fill: none;
  stroke-width: 1.15;
  pointer-events: none;
}

.trace path:nth-of-type(1) {
  stroke: rgba(240, 163, 46, 0.46);
}
.trace path:nth-of-type(2) {
  stroke: rgba(122, 223, 209, 0.4);
}
.trace path:nth-of-type(3) {
  stroke: rgba(239, 246, 240, 0.24);
}
.trace path:nth-of-type(4) {
  stroke: rgba(240, 163, 46, 0.2);
}
.trace circle {
  fill: var(--amber);
  stroke: none;
}
.trace circle:nth-of-type(2),
.trace circle:nth-of-type(4) {
  fill: var(--aqua-bright);
}

.hero__top,
.hero__body,
.hero__foot {
  position: relative;
  z-index: 1;
}

.hero__top {
  display: flex;
  align-items: center;
  gap: 11px;
}

.hero__brandmark {
  display: block;
  width: 38px;
  height: 38px;
}

.hero__brandline {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  color: rgba(238, 245, 239, 0.85);
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.08em;
}

.hero__brandline i {
  width: 18px;
  height: 1px;
  background: rgba(238, 245, 239, 0.35);
}

.hero__body {
  margin: auto 0;
  padding: 20px 0;
}

.hero__overline {
  margin: 0 0 15px;
  color: rgba(240, 163, 46, 0.9);
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0.14em;
}

.hero__body h1 {
  margin: 0 0 24px -5px;
  color: #f3f8f3;
  font-family: var(--font-display);
  font-size: clamp(76px, 11.5vw, 157px);
  font-weight: 700;
  line-height: 0.8;
  letter-spacing: -0.005em;
}

.hero__statement {
  margin: 0 0 19px;
  color: #f1f6f0;
  font-size: clamp(21px, 2.4vw, 30px);
  font-weight: 600;
  line-height: 1.5;
  letter-spacing: 0.02em;
}

.hero__desc {
  max-width: 32em;
  margin: 0;
  color: rgba(237, 244, 238, 0.57);
  font-size: 13px;
  line-height: 1.85;
}

.hero__foot {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 24px;
  padding-top: 18px;
  border-top: 1px solid rgba(255, 255, 255, 0.11);
  color: rgba(237, 244, 238, 0.56);
  font-size: 11.5px;
}

.hero__foot-item {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.login__panel {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: 44px 44px 40px;
  background: var(--canvas);
  border-left: 1px solid var(--line);
}

.login__box {
  width: min(392px, 100%);
}

.login__eyebrow {
  margin: 0 0 22px;
  color: var(--aqua);
  font-family: var(--font-display);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.13em;
}

.login__box h2 {
  margin: 0 0 12px;
  font-family: var(--font-display);
  font-size: clamp(31px, 3.2vw, 41px);
  font-weight: 700;
  line-height: 1.15;
  color: var(--text);
}

.login__lead {
  max-width: 28em;
  margin: 0 0 32px;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.8;
}

.login__form {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.field__label {
  color: var(--text);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.login__form :deep(.el-input__wrapper) {
  min-height: 46px;
  padding: 0 12px;
  background: var(--surface);
}

.login__form :deep(.el-input__inner) {
  font-size: 14px;
}

.login__error {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin: 0;
  padding: 10px 12px;
  color: #9e3727;
  background: var(--coral-soft);
  border: 1px solid rgba(216, 90, 70, 0.22);
  border-radius: 3px;
  font-size: 12.5px;
  line-height: 1.6;
}

.login__error svg {
  width: 15px;
  height: 15px;
  flex: 0 0 auto;
  margin-top: 2px;
}

.login__submit {
  width: 100%;
  height: 47px;
  justify-content: space-between;
  padding: 0 16px 0 19px;
  margin-top: 4px;
  font-size: 14px;
}

.login__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 15px;
  margin-top: 28px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 11px;
}

.login__meta-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.login__meta-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--aqua);
}

.login__copy {
  position: absolute;
  bottom: 20px;
  left: 0;
  width: 100%;
  margin: 0;
  color: var(--muted-2);
  font-family: var(--font-display);
  font-size: 9.5px;
  letter-spacing: 0.16em;
  text-align: center;
}

@media (max-width: 980px) {
  .login {
    grid-template-columns: 1fr;
  }
  .login__hero {
    min-height: 44vh;
    padding: 26px 24px 24px;
  }
  .hero__body {
    padding: 30px 0 24px;
  }
  .hero__body h1 {
    margin-bottom: 17px;
    font-size: clamp(62px, 15vw, 96px);
  }
  .hero__statement {
    font-size: 21px;
  }
  .hero__desc {
    display: none;
  }
  .login__panel {
    min-height: 0;
    padding: 34px 24px 48px;
    border-left: 0;
    border-top: 1px solid var(--line);
  }
  .login__copy {
    display: none;
  }
}

@media (max-width: 560px) {
  .login__hero {
    min-height: 38vh;
    padding: 20px 18px 20px;
  }
  .hero__body h1 {
    font-size: 64px;
  }
  .hero__statement {
    margin-bottom: 0;
    font-size: 17px;
  }
  .hero__foot {
    display: none;
  }
  .login__panel {
    padding: 28px 18px 38px;
  }
}
</style>
