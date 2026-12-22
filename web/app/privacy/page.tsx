import type { Metadata } from "next";
import { cardCls, eyebrowCls } from "@/components/ui";

export const metadata: Metadata = {
  title: "Privacy policy",
  description: "What Coverly stores, who receives it, and how to delete it.",
};

const linkCls = "underline underline-offset-4 hover:text-ink";

export default function PrivacyPage() {
  return (
    <article className="mx-auto max-w-5xl space-y-8">
      <header className="space-y-3 pt-4 sm:pt-10">
        <p className={eyebrowCls}>Legal</p>
        <h1 className="font-display text-4xl font-semibold leading-tight tracking-tight text-ink sm:text-5xl">
          Privacy policy
        </h1>
        <p className="text-sm text-ink-3">Last updated 2026-12-22</p>
      </header>
      <div className="max-w-3xl space-y-6">
        <section className={`${cardCls} space-y-3 p-6 sm:p-8`}>
          <h2 className="font-display text-2xl font-semibold text-ink">What we store</h2>
          <ul className="space-y-2 text-sm leading-relaxed text-ink-2">
            <li>Your account email, handled by Supabase Auth.</li>
            <li>Your plans: the syllabus text you submit, the topic list, and the videos and time ranges we pick.</li>
            <li>Your progress: which ranges you marked done and the time you spent.</li>
            <li>If you connect Google Calendar: a refresh token, stored encrypted, used only to create and update your study events.</li>
            <li>If you turn on reminders: a browser push subscription (an endpoint and keys from your browser).</li>
            <li>Basic server logs (IP address, request path, errors) for security and debugging.</li>
            <li>We do not run ads and we do not sell data.</li>
          </ul>
        </section>
        <section className={`${cardCls} space-y-3 p-6 sm:p-8`}>
          <h2 className="font-display text-2xl font-semibold text-ink">Third parties that receive data</h2>
          <ul className="space-y-2 text-sm leading-relaxed text-ink-2">
            <li>YouTube API Services: we search and read video metadata through the YouTube Data API. By using Coverly you also agree to the <a className={linkCls} href="https://www.youtube.com/t/terms" rel="noopener noreferrer">YouTube Terms of Service</a>, and Google handles that data under the <a className={linkCls} href="https://policies.google.com/privacy" rel="noopener noreferrer">Google Privacy Policy</a>.</li>
            <li>Language model providers (Groq, Google Gemini, OpenRouter): your syllabus text and short transcript excerpts are sent to parse topics and tag segments. The Google Gemini free tier may use inputs to improve Google products, so do not submit anything private.</li>
            <li>Supabase: hosts sign-in and the database.</li>
            <li>Google Calendar, only if you connect it.</li>
          </ul>
        </section>
        <section className={`${cardCls} space-y-3 p-6 sm:p-8`}>
          <h2 className="font-display text-2xl font-semibold text-ink">Your choices</h2>
          <ul className="space-y-2 text-sm leading-relaxed text-ink-2">
            <li>Disconnect Google Calendar or turn off reminders in Settings at any time.</li>
            <li>To delete your account and all stored plans, <a className={linkCls} href="https://github.com/Rohith-sp/coverly/issues" rel="noopener noreferrer">open an issue on GitHub</a>.</li>
            <li>We keep your data until you ask us to delete it.</li>
          </ul>
        </section>
      </div>
    </article>
  );
}
