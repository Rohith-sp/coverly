"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { isSupabaseAuthConfigured } from "@/lib/supabase/config";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";
import { ErrorBox } from "@/components/ErrorBox";
import { btn2Cls, btnCls, cardCls, inputCls } from "@/components/ui";

export type AuthMode = "signin" | "signup" | "forgot" | "reset";

interface AuthFormProps {
  initialMode?: AuthMode;
  nextPath?: string;
  initialError?: string | null;
  hasRecoverySession?: boolean;
}

function isEmailNotConfirmedError(err: { code?: string; message?: string }): boolean {
  return (
    err.code === "email_not_confirmed" ||
    /email\s+not\s+confirmed/i.test(err.message ?? "")
  );
}

function getEmailRedirectTo(nextPath: string): string {
  const base = `${window.location.origin}/auth/callback`;
  if (nextPath && nextPath !== "/") {
    return `${base}?next=${encodeURIComponent(nextPath)}`;
  }
  return base;
}

export function AuthForm({
  initialMode = "signin",
  nextPath = "/",
  initialError = null,
  hasRecoverySession = false,
}: AuthFormProps) {
  const router = useRouter();
  const configured = isSupabaseAuthConfigured();

  const resolvedInitialMode: AuthMode =
    initialMode === "reset" && !hasRecoverySession ? "forgot" : initialMode;

  const [mode, setMode] = useState<AuthMode | "verify">(resolvedInitialMode);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [busy, setBusy] = useState(false);
  const [resendBusy, setResendBusy] = useState(false);
  const [error, setError] = useState<string | null>(
    initialError === "verification_failed"
      ? "Your verification or reset link is invalid or has expired. Please sign in or request a new link."
      : null,
  );
  const [notice, setNotice] = useState<string | null>(null);
  const [unverifiedEmail, setUnverifiedEmail] = useState<string | null>(null);
  const [pendingVerifyEmail, setPendingVerifyEmail] = useState("");
  const [resetEmailSent, setResetEmailSent] = useState<string | null>(null);

  useEffect(() => {
    if (!configured) return;
    const supabase = createSupabaseBrowserClient();
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event) => {
      if (event === "PASSWORD_RECOVERY") {
        setMode("reset");
        setError(null);
        setNotice(null);
      }
    });
    return () => {
      subscription.unsubscribe();
    };
  }, [configured]);

  if (!configured) {
    return (
      <div className={`${cardCls} mx-auto max-w-md space-y-4 p-6 sm:p-8`}>
        <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-amber-50 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300">
          <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="h-5 w-5">
            <path
              fillRule="evenodd"
              d="M8.485 2.495c.673-1.167 2.357-1.167 3.03 0l6.28 10.875c.673 1.167-.17 2.625-1.516 2.625H3.72c-1.347 0-2.189-1.458-1.515-2.625L8.485 2.495ZM10 5a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-1.5 0v-3.5A.75.75 0 0 1 10 5Zm0 9a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"
              clipRule="evenodd"
            />
          </svg>
        </div>
        <div className="space-y-1.5">
          <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-slate-50">
            Supabase Auth is not configured
          </h1>
          <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-400">
            Authentication is disabled because{" "}
            <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium text-slate-800 dark:bg-slate-800 dark:text-slate-200">
              NEXT_PUBLIC_SUPABASE_URL
            </code>{" "}
            and{" "}
            <code className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium text-slate-800 dark:bg-slate-800 dark:text-slate-200">
              NEXT_PUBLIC_SUPABASE_ANON_KEY
            </code>{" "}
            are not set in your environment.
          </p>
        </div>
        <p className="text-xs leading-relaxed text-slate-500 dark:text-slate-400">
          Add both variables to <code className="font-mono">web/.env.local</code> to enable sign
          in, or continue using Coverly in local unauthenticated mode.
        </p>
        <div className="pt-1">
          <Link href="/" className={btnCls}>
            Back to home
          </Link>
        </div>
      </div>
    );
  }

  function switchTab(nextMode: AuthMode) {
    setMode(nextMode);
    setError(null);
    setNotice(null);
    setUnverifiedEmail(null);
    setResetEmailSent(null);
  }

  async function handleResend(targetEmail: string) {
    setResendBusy(true);
    setError(null);
    setNotice(null);
    try {
      const supabase = createSupabaseBrowserClient();
      const { error: resendError } = await supabase.auth.resend({
        type: "signup",
        email: targetEmail,
        options: {
          emailRedirectTo: getEmailRedirectTo(nextPath),
        },
      });
      if (resendError) {
        setError(resendError.message);
        return;
      }
      setNotice(`Verification email sent to ${targetEmail}. Check your inbox and spam folder.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not resend verification email.");
    } finally {
      setResendBusy(false);
    }
  }

  async function handleSignIn(e: React.FormEvent) {
    e.preventDefault();
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !password) {
      setError("Enter both your email address and password.");
      return;
    }

    setBusy(true);
    setError(null);
    setNotice(null);
    setUnverifiedEmail(null);

    try {
      const supabase = createSupabaseBrowserClient();
      const { error: signInError } = await supabase.auth.signInWithPassword({
        email: trimmedEmail,
        password,
      });

      if (signInError) {
        if (isEmailNotConfirmedError(signInError)) {
          setUnverifiedEmail(trimmedEmail);
          setBusy(false);
          return;
        }
        setError(signInError.message);
        setBusy(false);
        return;
      }

      router.push(nextPath);
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed.");
      setBusy(false);
    }
  }

  async function handleSignUp(e: React.FormEvent) {
    e.preventDefault();
    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      setError("Enter a valid email address.");
      return;
    }
    if (password.length < 6) {
      setError("Password must be at least 6 characters.");
      return;
    }

    setBusy(true);
    setError(null);
    setNotice(null);

    try {
      const supabase = createSupabaseBrowserClient();
      const { data, error: signUpError } = await supabase.auth.signUp({
        email: trimmedEmail,
        password,
        options: {
          emailRedirectTo: getEmailRedirectTo(nextPath),
        },
      });

      if (signUpError) {
        setError(signUpError.message);
        setBusy(false);
        return;
      }

      if (data.session) {
        router.push(nextPath);
        router.refresh();
        return;
      }

      setPendingVerifyEmail(trimmedEmail);
      setMode("verify");
      setBusy(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create account.");
      setBusy(false);
    }
  }

  async function handleForgotPassword(e: React.FormEvent) {
    e.preventDefault();
    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      setError("Enter the email address for your account.");
      return;
    }

    setBusy(true);
    setError(null);
    setNotice(null);

    try {
      const supabase = createSupabaseBrowserClient();
      const { error: resetError } = await supabase.auth.resetPasswordForEmail(trimmedEmail, {
        redirectTo: `${window.location.origin}/auth/callback?next=/login`,
      });

      if (resetError) {
        setError(resetError.message);
        setBusy(false);
        return;
      }

      setResetEmailSent(trimmedEmail);
      setBusy(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send password reset email.");
      setBusy(false);
    }
  }

  async function handleUpdatePassword(e: React.FormEvent) {
    e.preventDefault();
    if (password.length < 6) {
      setError("New password must be at least 6 characters.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setBusy(true);
    setError(null);
    setNotice(null);

    try {
      const supabase = createSupabaseBrowserClient();
      const { error: updateError } = await supabase.auth.updateUser({
        password,
      });

      if (updateError) {
        setError(updateError.message);
        setBusy(false);
        return;
      }

      router.push("/");
      router.refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update password.");
      setBusy(false);
    }
  }

  if (mode === "verify") {
    return (
      <div className={`${cardCls} mx-auto max-w-md space-y-5 p-6 sm:p-8`}>
        <div className="inline-flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-400">
          <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="h-5 w-5">
            <path d="M3 4a2 2 0 0 0-2 2v1.161l8.441 4.221a1.25 1.25 0 0 0 1.118 0L19 7.162V6a2 2 0 0 0-2-2H3Z" />
            <path d="m19 8.839-7.77 3.885a2.75 2.75 0 0 1-2.46 0L1 8.839V14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V8.839Z" />
          </svg>
        </div>

        <div className="space-y-2">
          <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-slate-50">
            Check your email to verify your account
          </h1>
          <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-400">
            We sent a verification link to{" "}
            <span className="font-semibold text-slate-900 dark:text-slate-100">
              {pendingVerifyEmail}
            </span>
            . Click the link in the email to activate your account and continue.
          </p>
        </div>

        {error && <ErrorBox message={error} />}

        {notice && (
          <div
            role="status"
            className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-900 dark:border-emerald-900/70 dark:bg-emerald-950/40 dark:text-emerald-200"
          >
            {notice}
          </div>
        )}

        <div className="flex flex-col gap-2.5 pt-1">
          <button
            type="button"
            disabled={resendBusy}
            onClick={() => void handleResend(pendingVerifyEmail)}
            className={btnCls}
          >
            {resendBusy && (
              <span
                aria-hidden="true"
                className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white"
              />
            )}
            {resendBusy ? "Sending..." : "Resend verification email"}
          </button>
          <button
            type="button"
            disabled={resendBusy}
            onClick={() => switchTab("signin")}
            className={btn2Cls}
          >
            Back to sign in
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className={`${cardCls} mx-auto max-w-md space-y-6 p-6 sm:p-8`}>
      {mode !== "reset" && mode !== "forgot" && (
        <div
          role="tablist"
          aria-label="Authentication mode"
          className="grid grid-cols-2 gap-1 rounded-xl bg-slate-100 p-1 dark:bg-slate-800/80"
        >
          <button
            type="button"
            role="tab"
            aria-selected={mode === "signin"}
            disabled={busy}
            onClick={() => switchTab("signin")}
            className={`rounded-lg px-3 py-2 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 ${
              mode === "signin"
                ? "bg-white text-slate-900 shadow-xs dark:bg-slate-900 dark:text-slate-50"
                : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "signup"}
            disabled={busy}
            onClick={() => switchTab("signup")}
            className={`rounded-lg px-3 py-2 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 ${
              mode === "signup"
                ? "bg-white text-slate-900 shadow-xs dark:bg-slate-900 dark:text-slate-50"
                : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            Create account
          </button>
        </div>
      )}

      <div className="space-y-1">
        <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-slate-50">
          {mode === "signin" && "Welcome back"}
          {mode === "signup" && "Create your Coverly account"}
          {mode === "forgot" && "Reset your password"}
          {mode === "reset" && "Set a new password"}
        </h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          {mode === "signin" && "Sign in to build and revisit your YouTube watch plans."}
          {mode === "signup" && "Save your syllabi and watch plans across sessions."}
          {mode === "forgot" && "Enter your email and we will send you a password reset link."}
          {mode === "reset" && "Choose a new password for your Coverly account."}
        </p>
      </div>

      {error && <ErrorBox message={error} />}

      {notice && (
        <div
          role="status"
          className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-medium text-emerald-900 dark:border-emerald-900/70 dark:bg-emerald-950/40 dark:text-emerald-200"
        >
          {notice}
        </div>
      )}

      {unverifiedEmail && (
        <div
          role="alert"
          className="space-y-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-900/70 dark:bg-amber-950/40 dark:text-amber-200"
        >
          <p className="font-semibold">Email not verified yet</p>
          <p className="text-xs leading-relaxed">
            Please verify <span className="font-semibold">{unverifiedEmail}</span> before signing
            in. Check your inbox or request a fresh verification email below.
          </p>
          <button
            type="button"
            disabled={resendBusy}
            onClick={() => void handleResend(unverifiedEmail)}
            className={btn2Cls}
          >
            {resendBusy ? "Sending..." : "Resend verification email"}
          </button>
        </div>
      )}

      {mode === "forgot" && resetEmailSent ? (
        <div className="space-y-4">
          <div
            role="status"
            className="rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900 dark:border-emerald-900/70 dark:bg-emerald-950/40 dark:text-emerald-200"
          >
            <p className="font-semibold">Reset link sent</p>
            <p className="mt-1 text-xs leading-relaxed">
              If an account exists for <span className="font-semibold">{resetEmailSent}</span>, a
              password reset link is on its way.
            </p>
          </div>
          <button
            type="button"
            onClick={() => switchTab("signin")}
            className={`${btn2Cls} w-full`}
          >
            Back to sign in
          </button>
        </div>
      ) : mode === "reset" ? (
        <form onSubmit={handleUpdatePassword} className="space-y-4" noValidate>
          <div className="space-y-1.5">
            <label
              htmlFor="new-password"
              className="block text-sm font-medium text-slate-900 dark:text-slate-100"
            >
              New password
            </label>
            <input
              id="new-password"
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              required
              minLength={6}
              disabled={busy}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="At least 6 characters"
              className={inputCls}
            />
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="confirm-password"
              className="block text-sm font-medium text-slate-900 dark:text-slate-100"
            >
              Confirm new password
            </label>
            <input
              id="confirm-password"
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              required
              minLength={6}
              disabled={busy}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter your password"
              className={inputCls}
            />
          </div>

          <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-600 dark:text-slate-400">
            <input
              type="checkbox"
              checked={showPassword}
              onChange={(e) => setShowPassword(e.target.checked)}
              className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
            />
            Show password
          </label>

          <button type="submit" disabled={busy} className={`${btnCls} w-full`}>
            {busy && (
              <span
                aria-hidden="true"
                className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white"
              />
            )}
            {busy ? "Updating password..." : "Update password"}
          </button>
        </form>
      ) : (
        <form
          onSubmit={
            mode === "signin"
              ? handleSignIn
              : mode === "signup"
                ? handleSignUp
                : handleForgotPassword
          }
          className="space-y-4"
          noValidate
        >
          <div className="space-y-1.5">
            <label
              htmlFor="auth-email"
              className="block text-sm font-medium text-slate-900 dark:text-slate-100"
            >
              Email
            </label>
            <input
              id="auth-email"
              type="email"
              autoComplete="email"
              required
              disabled={busy}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              className={inputCls}
            />
          </div>

          {mode !== "forgot" && (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <label
                  htmlFor="auth-password"
                  className="block text-sm font-medium text-slate-900 dark:text-slate-100"
                >
                  Password
                </label>
                {mode === "signin" && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => switchTab("forgot")}
                    className="text-xs font-medium text-indigo-600 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 dark:text-indigo-400"
                  >
                    Forgot password?
                  </button>
                )}
              </div>
              <div className="relative">
                <input
                  id="auth-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete={mode === "signin" ? "current-password" : "new-password"}
                  required
                  minLength={mode === "signup" ? 6 : undefined}
                  disabled={busy}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={mode === "signup" ? "At least 6 characters" : "Enter your password"}
                  className={`${inputCls} pr-16`}
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute inset-y-0 right-2 my-1 rounded px-2 text-xs font-medium text-slate-500 hover:text-slate-800 focus-visible:outline-2 focus-visible:outline-indigo-500 dark:text-slate-400 dark:hover:text-slate-200"
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
            </div>
          )}

          <button type="submit" disabled={busy} className={`${btnCls} w-full`}>
            {busy && (
              <span
                aria-hidden="true"
                className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white"
              />
            )}
            {mode === "signin" && (busy ? "Signing in..." : "Sign in")}
            {mode === "signup" && (busy ? "Creating account..." : "Create account")}
            {mode === "forgot" && (busy ? "Sending reset link..." : "Send reset link")}
          </button>

          {mode === "forgot" && (
            <button
              type="button"
              disabled={busy}
              onClick={() => switchTab("signin")}
              className={`${btn2Cls} w-full`}
            >
              Back to sign in
            </button>
          )}
        </form>
      )}
    </div>
  );
}
