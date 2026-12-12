import { Logo } from "@/components/Shell";
import { field } from "@/lib/ui";

const POINTS = [
  { title: "Answers with sources", text: "Every answer cites the passages it rests on, down to the page or section." },
  { title: "Honest when it can't answer", text: "If your documents don't cover a question, it says so instead of guessing." },
  { title: "Versions, not copies", text: "Upload a changed file and it becomes a new version of the same document." },
];

export function AuthLayout({
  title,
  intro,
  children,
  footer,
}: {
  title: string;
  intro?: string;
  children: React.ReactNode;
  footer: React.ReactNode;
}) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      <aside className="relative hidden flex-col justify-between overflow-hidden bg-accent px-12 py-10 text-accent-ink lg:flex xl:px-16">
        <div className="flex items-center gap-3">
          <span className="rounded-md ring-1 ring-white/25">
            <Logo className="size-8" />
          </span>
          <span className="text-[17px] font-semibold tracking-tight">Knowledge</span>
        </div>

        <div className="max-w-md">
          <p className="text-[28px] leading-snug font-semibold tracking-tight">
            Ask your company&apos;s documents, and see where every answer comes from.
          </p>
          <ul className="mt-10 space-y-6">
            {POINTS.map((point) => (
              <li key={point.title} className="border-l-2 border-mark/80 pl-4">
                <p className="font-medium">{point.title}</p>
                <p className="mt-0.5 text-[14px] opacity-80">{point.text}</p>
              </li>
            ))}
          </ul>
        </div>

        <p className="text-[13px] opacity-70">PDF, Word, Markdown, text and CSV files.</p>
      </aside>

      <div className="flex flex-col bg-surface px-6 py-10 sm:px-12 lg:px-20">
        <div className="flex items-center gap-2.5 lg:hidden">
          <Logo />
          <span className="font-semibold tracking-tight">Knowledge</span>
        </div>
        <div className="mx-auto my-auto w-full max-w-sm py-12">
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          {intro && <p className="mt-1.5 text-muted">{intro}</p>}
          <div className="mt-8">{children}</div>
          <p className="mt-8 text-muted">{footer}</p>
        </div>
      </div>
    </div>
  );
}

export function Field({
  id,
  label,
  hint,
  ...props
}: { id: string; label: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div className="mt-4 first:mt-0">
      <label htmlFor={id} className="text-[13.5px] font-medium">
        {label}
      </label>
      <input
        id={id}
        aria-describedby={hint ? `${id}-hint` : undefined}
        className={`${field} mt-1.5`}
        {...props}
      />
      {hint && (
        <p id={`${id}-hint`} className="mt-1 text-[13px] text-muted">
          {hint}
        </p>
      )}
    </div>
  );
}
