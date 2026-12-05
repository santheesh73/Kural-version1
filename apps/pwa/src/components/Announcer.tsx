/** Status announcer: every progress message goes through one polite live region. */
export function Announcer({ message }: { message: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-atomic="true"
      className="min-h-12 rounded-xl border-2 border-white/40 p-4 text-2xl"
    >
      {message}
    </div>
  );
}
