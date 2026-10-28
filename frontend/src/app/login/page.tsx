import { CircleCheck, Database, ShieldCheck } from "lucide-react";

import { LoginForm } from "@/components/LoginForm";
import { Wordmark } from "@/components/Wordmark";

/** The first viewport shows the mechanism: a cited figure and the fact it was checked against. */
function Specimen() {
  return (
    <figure aria-label="Example answer" className="relative mx-auto w-full max-w-xl">
      <div className="rounded-lg border border-rule bg-sheet shadow-lift">
        <p className="border-b border-rule px-6 py-4 text-[1.0625rem] font-bold tracking-[-0.01em] text-ink">
          What was Apple&apos;s total revenue in fiscal 2024?
        </p>
        <div className="px-6 py-5">
          <p className="font-serif text-[1.0625rem] leading-[1.7] text-ink">
            Apple&apos;s total net sales for fiscal 2024 were <span className="marker">$391.0 billion</span>
            <span className="mx-0.5 inline-flex -translate-y-[0.35em] rounded-[3px] border border-ink bg-marker px-1 font-sans text-[11px] font-bold leading-[1.35]">
              1
            </span>
            , up 2% from fiscal 2023.
            <span className="mx-0.5 inline-flex -translate-y-[0.35em] rounded-[3px] border border-rule-strong px-1 font-sans text-[11px] font-bold leading-[1.35] text-ink-2">
              2
            </span>
          </p>
          <p className="mt-4 flex items-center gap-1.5 border-t border-rule pt-3 text-xs font-semibold text-tick">
            <CircleCheck size={14} strokeWidth={2.2} aria-hidden="true" />2 of 2 claims verified against sources
          </p>
        </div>
      </div>
      <div className="relative -mt-3 ml-auto w-[88%] rounded-lg border border-rule bg-sheet p-5 shadow-lift sm:-mr-6">
        <p className="flex items-center gap-1.5 text-xs font-semibold text-ink-3">
          <Database size={13} strokeWidth={2} aria-hidden="true" />
          Source 1 · XBRL fact, AAPL 10-K FY2024
        </p>
        <table className="mt-2 w-full text-[13px]">
          <tbody>
            <tr className="border-t border-rule">
              <th scope="row" className="py-1.5 pr-3 text-left font-semibold text-ink-3">
                Concept
              </th>
              <td className="py-1.5 font-mono text-[12px]">Revenues</td>
            </tr>
            <tr className="border-t border-rule">
              <th scope="row" className="py-1.5 pr-3 text-left font-semibold text-ink-3">
                Value
              </th>
              <td className="py-1.5">
                <span className="marker">391,035,000,000 USD</span>
              </td>
            </tr>
            <tr className="border-t border-rule">
              <th scope="row" className="py-1.5 pr-3 text-left font-semibold text-ink-3">
                Period
              </th>
              <td className="py-1.5">FY2024 (2023-10-01 → 2024-09-28)</td>
            </tr>
          </tbody>
        </table>
      </div>
      <figcaption className="mt-4 text-center text-xs text-ink-3">Example answer. Real answers cite the exact passage or fact they came from.</figcaption>
    </figure>
  );
}

export default function LoginPage() {
  return (
    <main className="grid min-h-screen lg:grid-cols-[minmax(0,1.15fr)_minmax(24rem,0.85fr)]">
      <section className="order-2 flex items-center border-t border-rule bg-desk-2 px-5 py-10 sm:px-10 lg:order-1 lg:border-r lg:border-t-0 lg:py-16">
        <div className="mx-auto w-full max-w-xl">
          <Specimen />
        </div>
      </section>
      <section className="order-1 flex items-center px-5 py-10 sm:px-10 lg:order-2">
        <div className="mx-auto w-full max-w-sm">
          <Wordmark className="text-ink" />
          <h1 className="mt-10 text-[2rem] font-bold leading-[1.1] tracking-[-0.025em] text-ink">Answers you can check.</h1>
          <p className="mb-8 mt-3 text-[15px] leading-relaxed text-ink-2">
            Verified, cited answers from SEC filings and your team&apos;s notes. Sign in to your team&apos;s workspace.
          </p>
          <LoginForm />
          <p className="mt-8 flex items-start gap-2 text-xs leading-relaxed text-ink-3">
            <ShieldCheck size={15} strokeWidth={2} aria-hidden="true" className="mt-px shrink-0 text-tick" />
            Each team&apos;s notes, conversations and memories are isolated in the database. Other teams can&apos;t see them, and neither
            can the model providers that might train on them.
          </p>
        </div>
      </section>
    </main>
  );
}
