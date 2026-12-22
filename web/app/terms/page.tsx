import type { Metadata } from "next";
import { cardCls, eyebrowCls } from "@/components/ui";

export const metadata: Metadata = {
  title: "Terms of use",
  description: "Terms for using Coverly.",
};

const linkCls = "underline underline-offset-4 hover:text-ink";

export default function TermsPage() {
  return (
    <article className="mx-auto max-w-5xl space-y-8">
      <header className="space-y-3 pt-4 sm:pt-10">
        <p className={eyebrowCls}>Legal</p>
        <h1 className="font-display text-4xl font-semibold leading-tight tracking-tight text-ink sm:text-5xl">
          Terms of use
        </h1>
        <p className="text-sm text-ink-3">Last updated 2026-12-22</p>
      </header>
      <div className="max-w-3xl space-y-6">
        <section className={`${cardCls} space-y-3 p-6 sm:p-8`}>
          <h2 className="font-display text-2xl font-semibold text-ink">Using Coverly</h2>
          <ul className="space-y-2 text-sm leading-relaxed text-ink-2">
            <li>Coverly is free and provided as is, with no guarantee of availability or accuracy.</li>
            <li>It suggests videos and time ranges. It can pick wrong ones. Check them before relying on them.</li>
            <li>Do not use it to abuse the service, bypass limits, or send content you have no right to submit.</li>
            <li>We may limit usage per account or per IP, and may suspend accounts that misuse the service.</li>
          </ul>
        </section>
        <section className={`${cardCls} space-y-3 p-6 sm:p-8`}>
          <h2 className="font-display text-2xl font-semibold text-ink">YouTube content</h2>
          <ul className="space-y-2 text-sm leading-relaxed text-ink-2">
            <li>Coverly uses YouTube API Services. By using it you agree to be bound by the <a className={linkCls} href="https://www.youtube.com/t/terms" rel="noopener noreferrer">YouTube Terms of Service</a>.</li>
            <li>Videos belong to their creators and play on YouTube. Coverly links to them and does not host or copy them.</li>
            <li>Google&apos;s handling of data is described in the <a className={linkCls} href="https://policies.google.com/privacy" rel="noopener noreferrer">Google Privacy Policy</a>.</li>
          </ul>
        </section>
        <section className={`${cardCls} space-y-3 p-6 sm:p-8`}>
          <h2 className="font-display text-2xl font-semibold text-ink">Liability and changes</h2>
          <ul className="space-y-2 text-sm leading-relaxed text-ink-2">
            <li>To the extent the law allows, we are not liable for losses from using the service.</li>
            <li>We may change or stop the service, and may update these terms. The date above shows the latest version.</li>
            <li>Questions or requests: <a className={linkCls} href="https://github.com/Rohith-sp/coverly/issues" rel="noopener noreferrer">open an issue on GitHub</a>.</li>
          </ul>
        </section>
      </div>
    </article>
  );
}
