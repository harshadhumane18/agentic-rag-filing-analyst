/** A folded sheet with one marked line: the product in one glyph. */
export function Wordmark({ className = "" }: { className?: string }) {
  return (
    <span className={`inline-flex items-center gap-2.5 ${className}`}>
      <svg viewBox="0 0 28 32" width="22" height="25" aria-hidden="true" className="shrink-0">
        <path d="M2 1.5h16.5L26 9v21.5H2z" fill="#fff" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
        <path d="M18.5 1.5V9H26" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
        <rect x="5.5" y="13" width="15" height="4.2" rx="1" fill="var(--color-marker)" />
        <path d="M6.5 15.1h13M6.5 21h13M6.5 25.5h9" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
      </svg>
      <span className="text-[15px] font-bold tracking-[-0.01em]">Filing Analyst</span>
    </span>
  );
}
