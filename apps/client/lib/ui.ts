// Shared class names, so buttons and fields look the same on every screen.
const base =
  "inline-flex items-center justify-center gap-2 rounded-md font-medium whitespace-nowrap transition-colors disabled:cursor-not-allowed disabled:opacity-50";

export const button = {
  primary: `${base} h-9 bg-accent px-3.5 text-accent-ink hover:bg-accent/90`,
  secondary: `${base} h-9 border border-rule bg-surface px-3.5 text-ink hover:bg-sunken`,
  small: `${base} h-7 border border-rule bg-surface px-2.5 text-[13px] text-ink hover:bg-sunken`,
  ghost: `${base} h-8 px-2 text-muted hover:bg-sunken hover:text-ink`,
  icon: `${base} size-8 text-muted hover:bg-sunken hover:text-ink`,
};

export const field =
  "block h-10 w-full rounded-md border border-rule bg-surface px-3 placeholder:text-faint focus:border-accent focus:outline-none focus-visible:outline-none focus:ring-3 focus:ring-accent/15";
