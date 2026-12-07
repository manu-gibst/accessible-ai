/**
 * Marks a part of the ClearLens design that the backend cannot do yet.
 *
 * To find everything left to build, run:  grep -rn "UNIMPLEMENTED" web-ui accessible_ai
 * Each spot has a code comment `UNIMPLEMENTED(<feature-id>): <what is missing>` and shows this
 * badge in the UI. Remove both when the feature is real.
 */
export function UnimplementedBadge({ className = '' }: { className?: string }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border border-[#FACC15]/60 bg-[#FACC15]/10 px-1.5 py-0.5 font-[family-name:var(--font-mono)] text-[10px] font-bold uppercase tracking-wider text-[#FACC15] ${className}`}
    >
      Unimplemented
    </span>
  );
}
