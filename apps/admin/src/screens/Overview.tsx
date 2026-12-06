import { useQuery } from "@tanstack/react-query";
import { getAcl, getAudit } from "../api";
import { Panel } from "./ui";

export function Overview() {
  const audit = useQuery({ queryKey: ["audit"], queryFn: getAudit });
  const acl = useQuery({ queryKey: ["acl"], queryFn: getAcl });
  const label = !audit.data
    ? "Checking audit chain…"
    : audit.data.ok
      ? `Audit chain verified (${audit.data.events ?? 0} events)`
      : `AUDIT CHAIN BROKEN: ${audit.data.error ?? "unknown"}`;
  return (
    <div className="space-y-6">
      <Panel id="audit-h" title="Audit chain">
        <p
          role="status"
          aria-live="polite"
          className={audit.data?.ok === false ? "font-bold text-red-800" : ""}
        >
          {label}
        </p>
      </Panel>
      <Panel id="acl-h" title="Egress allowlist">
        {acl.data && (
          <>
            <p>
              Allowed now: {acl.data.current.join(", ") || "none"}. Needed by published and
              in-review skills: {acl.data.needed.join(", ") || "none"}.
            </p>
            {acl.data.missing.length > 0 ? (
              <p className="font-semibold text-red-800">
                Missing: {acl.data.missing.join(", ")}. Regenerate with{" "}
                <code>scripts/gen_proxy_acl.py --from-db</code> and reload the proxy before
                approving.
              </p>
            ) : (
              <p>Nothing missing.</p>
            )}
          </>
        )}
      </Panel>
    </div>
  );
}
