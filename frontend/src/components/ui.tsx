import type { ButtonHTMLAttributes, ReactNode } from "react";

type Variant = "primary" | "secondary" | "ghost" | "danger" | "approve";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-ink text-white hover:bg-[#262f3c] active:bg-black",
  secondary: "border border-rule-strong bg-sheet text-ink hover:border-ink-3 hover:bg-desk/40",
  ghost: "text-ink-2 hover:bg-desk hover:text-ink",
  danger: "border border-strike/30 bg-sheet text-strike hover:bg-strike-soft",
  approve: "bg-tick text-white hover:bg-[#0f5938]",
};

export function buttonClass(variant: Variant = "primary", size: "sm" | "md" = "md"): string {
  const pad = size === "sm" ? "h-8 px-3 text-[13px]" : "h-10 px-4 text-sm";
  return `inline-flex items-center justify-center gap-2 rounded-md font-semibold transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-45 ${pad} ${VARIANTS[variant]}`;
}

export function Button({
  variant = "primary",
  size = "md",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md" }) {
  return <button type="button" {...props} className={`${buttonClass(variant, size)} ${className}`} />;
}

export const inputClass =
  "w-full rounded-md border border-rule-strong bg-sheet px-3 py-2 text-sm text-ink transition-colors duration-150 hover:border-ink-3 focus:border-note focus:outline-none focus:ring-2 focus:ring-note/25 disabled:opacity-50";

export const labelClass = "block text-[13px] font-semibold text-ink-2";

/** A white sheet on the desk: the one container in the system. */
export function Sheet({
  children,
  className = "",
  as: Tag = "section",
  ...rest
}: {
  children: ReactNode;
  className?: string;
  as?: "section" | "div" | "form" | "article";
} & Record<string, unknown>) {
  return (
    <Tag {...rest} className={`rounded-lg border border-rule bg-sheet shadow-sheet ${className}`}>
      {children}
    </Tag>
  );
}

/** Page heading block: a title and one plain sentence, no eyebrow. */
export function PageHead({ title, children, id }: { title: ReactNode; children?: ReactNode; id?: string }) {
  return (
    <div className="mb-6 max-w-3xl">
      <h1 id={id} className="text-[1.75rem] font-bold leading-tight tracking-[-0.02em] text-ink">
        {title}
      </h1>
      {children && <p className="mt-2 text-[15px] leading-relaxed text-ink-2">{children}</p>}
    </div>
  );
}

type Tone = "neutral" | "tick" | "strike" | "note" | "caution" | "marker";
const TONES: Record<Tone, string> = {
  neutral: "bg-desk text-ink-2",
  tick: "bg-tick-soft text-tick",
  strike: "bg-strike-soft text-strike",
  note: "bg-note-soft text-note",
  caution: "bg-caution-soft text-caution",
  marker: "bg-marker-soft text-ink",
};

export function Tag({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-semibold ${TONES[tone]}`}>
      {children}
    </span>
  );
}
