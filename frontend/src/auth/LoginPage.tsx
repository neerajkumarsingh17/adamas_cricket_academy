import { zodResolver } from '@hookform/resolvers/zod'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Navigate, useLocation } from 'react-router-dom'
import { z } from 'zod'
import { ApiError, authApi } from '../api/client'
import { useAuth } from './useAuth'

const passwordSchema = z.object({
  loginId: z.string().min(1, 'Enter your mobile number or email'),
  password: z.string().min(1, 'Enter your password'),
})
type PasswordFormValues = z.infer<typeof passwordSchema>

const mobileSchema = z.object({
  mobile: z.string().min(10, 'Enter a valid mobile number'),
})
type MobileFormValues = z.infer<typeof mobileSchema>

const otpSchema = z.object({
  otp: z.string().regex(/^\d{6}$/, 'Enter the 6-digit code'),
})
type OtpFormValues = z.infer<typeof otpSchema>

type Mode = 'password' | 'otp'

export function LoginPage() {
  const { status, login, loginWithOtp } = useAuth()
  const location = useLocation()
  const [mode, setMode] = useState<Mode>('password')

  if (status === 'authenticated') {
    // OTP logins are parents/students: the page they were on before (often
    // a staff URL from an earlier session) is usually one they can't open,
    // so they always start from their own dashboard.
    const from = (location.state as { from?: Location })?.from
    const target = mode === 'otp' ? '/dashboard' : (from?.pathname ?? '/dashboard')
    return <Navigate to={target} replace />
  }

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden bg-gradient-to-br from-blue-950 via-blue-900 to-slate-900 px-4 py-8">
      {/* Same orange/navy visual language as the public landing page —
          soft blurred glows instead of the flat brand-indigo gradient
          this page used before, so sign-in doesn't look like a different
          product from the marketing site a visitor just came from. */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -right-32 -top-32 h-96 w-96 rounded-full bg-orange-500/20 blur-3xl"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-32 -left-32 h-96 w-96 rounded-full bg-orange-400/10 blur-3xl"
      />

      <div className="relative w-full max-w-sm overflow-hidden rounded-xl bg-white shadow-2xl">
        <div className="h-1.5 w-full bg-gradient-to-r from-orange-500 via-orange-400 to-blue-900" />
        <div className="p-6 sm:p-8">
          <div className="mb-6 flex items-center gap-3">
            <img
              src="/aca-logo.png"
              alt="Adamas Cricket Academy"
              className="h-12 w-12 shrink-0 sm:h-14 sm:w-14"
            />
            <div>
              <h1 className="text-lg font-bold tracking-tight text-slate-900 sm:text-xl">
                Adamas Cricket Academy
              </h1>
              <p className="text-xs text-slate-500 sm:text-sm">
                Operations &amp; Athlete Management System
              </p>
            </div>
          </div>

          <div className="mb-6 flex rounded-md bg-slate-100 p-1 text-sm">
            <button
              type="button"
              onClick={() => setMode('password')}
              className={`flex-1 rounded px-3 py-1.5 font-medium transition ${
                mode === 'password' ? 'bg-white text-orange-600 shadow-sm' : 'text-slate-500'
              }`}
            >
              Password
            </button>
            <button
              type="button"
              onClick={() => setMode('otp')}
              className={`flex-1 rounded px-3 py-1.5 font-medium transition ${
                mode === 'otp' ? 'bg-white text-orange-600 shadow-sm' : 'text-slate-500'
              }`}
            >
              Mobile OTP
            </button>
          </div>

          {mode === 'password' ? (
            <PasswordLoginForm login={login} />
          ) : (
            <OtpLoginForm loginWithOtp={loginWithOtp} />
          )}
        </div>
      </div>
    </div>
  )
}

function ErrorBanner({ message }: { message: string | null }) {
  if (!message) return null
  return (
    <div className="mb-4 rounded-md bg-red-50 px-3 py-2 text-sm text-red-700" role="alert">
      {message}
    </div>
  )
}

function PasswordLoginForm({
  login,
}: {
  login: (loginId: string, password: string) => Promise<void>
}) {
  const [serverError, setServerError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<PasswordFormValues>({ resolver: zodResolver(passwordSchema) })

  async function onSubmit(values: PasswordFormValues) {
    setServerError(null)
    try {
      await login(values.loginId, values.password)
    } catch (err) {
      setServerError(err instanceof ApiError ? err.message : 'Something went wrong.')
    }
  }

  return (
    <form onSubmit={handleSubmit(onSubmit)} noValidate>
      <ErrorBanner message={serverError} />

      <label htmlFor="loginId" className="mb-1 block text-sm font-medium text-slate-700">
        Mobile number or email
      </label>
      <input
        id="loginId"
        type="text"
        autoComplete="username"
        className="mb-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-orange-500 focus:outline-none focus:ring-1 focus:ring-orange-500"
        {...register('loginId')}
      />
      {errors.loginId && <p className="mb-3 text-xs text-red-600">{errors.loginId.message}</p>}

      <label htmlFor="password" className="mb-1 block text-sm font-medium text-slate-700">
        Password
      </label>
      <input
        id="password"
        type="password"
        autoComplete="current-password"
        className="mb-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-orange-500 focus:outline-none focus:ring-1 focus:ring-orange-500"
        {...register('password')}
      />
      {errors.password && <p className="mb-3 text-xs text-red-600">{errors.password.message}</p>}

      <button
        type="submit"
        disabled={isSubmitting}
        className="mt-4 w-full rounded-md bg-gradient-to-r from-orange-500 to-orange-600 px-3 py-2 text-sm font-medium text-white shadow-sm shadow-orange-200 transition hover:from-orange-600 hover:to-orange-700 disabled:opacity-50"
      >
        {isSubmitting ? 'Signing in…' : 'Sign in'}
      </button>
    </form>
  )
}

function OtpLoginForm({
  loginWithOtp,
}: {
  loginWithOtp: (mobile: string, otp: string) => Promise<void>
}) {
  const [step, setStep] = useState<'mobile' | 'otp'>('mobile')
  const [mobile, setMobile] = useState('')
  const [serverError, setServerError] = useState<string | null>(null)
  const [infoMessage, setInfoMessage] = useState<string | null>(null)

  const mobileForm = useForm<MobileFormValues>({ resolver: zodResolver(mobileSchema) })
  const otpForm = useForm<OtpFormValues>({ resolver: zodResolver(otpSchema) })

  async function onRequestOtp(values: MobileFormValues) {
    setServerError(null)
    try {
      const response = await authApi.requestOtp({ mobile: values.mobile })
      setMobile(values.mobile)
      setInfoMessage(response.detail)
      setStep('otp')
    } catch (err) {
      setServerError(err instanceof ApiError ? err.message : 'Something went wrong.')
    }
  }

  async function onVerifyOtp(values: OtpFormValues) {
    setServerError(null)
    try {
      await loginWithOtp(mobile, values.otp)
    } catch (err) {
      setServerError(err instanceof ApiError ? err.message : 'Something went wrong.')
    }
  }

  if (step === 'mobile') {
    return (
      <form onSubmit={mobileForm.handleSubmit(onRequestOtp)} noValidate>
        <ErrorBanner message={serverError} />
        <label htmlFor="mobile" className="mb-1 block text-sm font-medium text-slate-700">
          Mobile number
        </label>
        <input
          id="mobile"
          type="tel"
          autoComplete="tel"
          placeholder="98765 43210"
          className="mb-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-orange-500 focus:outline-none focus:ring-1 focus:ring-orange-500"
          {...mobileForm.register('mobile')}
        />
        {mobileForm.formState.errors.mobile && (
          <p className="mb-3 text-xs text-red-600">
            {mobileForm.formState.errors.mobile.message}
          </p>
        )}
        <button
          type="submit"
          disabled={mobileForm.formState.isSubmitting}
          className="mt-4 w-full rounded-md bg-gradient-to-r from-orange-500 to-orange-600 px-3 py-2 text-sm font-medium text-white shadow-sm shadow-orange-200 transition hover:from-orange-600 hover:to-orange-700 disabled:opacity-50"
        >
          {mobileForm.formState.isSubmitting ? 'Sending…' : 'Send code'}
        </button>
      </form>
    )
  }

  return (
    <form onSubmit={otpForm.handleSubmit(onVerifyOtp)} noValidate>
      <ErrorBanner message={serverError} />
      {infoMessage && <p className="mb-4 text-sm text-slate-500">{infoMessage}</p>}
      <label htmlFor="otp" className="mb-1 block text-sm font-medium text-slate-700">
        6-digit code sent to {mobile}
      </label>
      <input
        id="otp"
        type="text"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        className="mb-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm tracking-widest focus:border-orange-500 focus:outline-none focus:ring-1 focus:ring-orange-500"
        {...otpForm.register('otp')}
      />
      {otpForm.formState.errors.otp && (
        <p className="mb-3 text-xs text-red-600">{otpForm.formState.errors.otp.message}</p>
      )}
      <button
        type="submit"
        disabled={otpForm.formState.isSubmitting}
        className="mt-4 w-full rounded-md bg-gradient-to-r from-orange-500 to-orange-600 px-3 py-2 text-sm font-medium text-white shadow-sm shadow-orange-200 transition hover:from-orange-600 hover:to-orange-700 disabled:opacity-50"
      >
        {otpForm.formState.isSubmitting ? 'Verifying…' : 'Verify and sign in'}
      </button>
      <button
        type="button"
        onClick={() => setStep('mobile')}
        className="mt-2 w-full text-center text-xs text-slate-500 hover:text-slate-700"
      >
        Use a different number
      </button>
    </form>
  )
}
