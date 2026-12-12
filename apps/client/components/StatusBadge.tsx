import type { ProcessingStatus } from "@/lib/api";

const LABEL: Record<ProcessingStatus, string> = {
  pending: "Queued",
  processing: "Processing",
  ready: "Ready",
  failed: "Failed",
};

const STYLE: Record<ProcessingStatus, { pill: string; dot: string }> = {
  pending: { pill: "bg-sunken text-muted ring-rule", dot: "bg-faint" },
  processing: { pill: "bg-warn/10 text-warn ring-warn/25", dot: "bg-warn animate-pulse" },
  ready: { pill: "bg-ok/10 text-ok ring-ok/25", dot: "bg-ok" },
  failed: { pill: "bg-bad/10 text-bad ring-bad/25", dot: "bg-bad" },
};

// Colour is never the only signal: the status is always spelled out.
export function StatusBadge({ status }: { status: ProcessingStatus | null }) {
  if (!status) return <span className="text-muted">Unknown</span>;
  const style = STYLE[status];
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[12.5px] font-medium ring-1 ring-inset ${style.pill}`}
    >
      <span aria-hidden className={`size-1.5 rounded-full ${style.dot}`} />
      {LABEL[status]}
    </span>
  );
}
