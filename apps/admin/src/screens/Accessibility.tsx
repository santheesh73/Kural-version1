import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { exportA11yReport, getA11yReport, getA11yReports } from "../api";
import { Feedback, Panel, btn, reason } from "./ui";

const TRIGGERS: Record<string, string> = {
  drift: "A skill step stopped working",
  captcha: "An unexpected CAPTCHA",
  explore: "Explore mode struggled",
};

/** Accessibility reports for pages Kural struggled with. They hold no personal data;
 *  export one and share it with the site owner yourself — Kural never sends them. */
export function Accessibility() {
  const list = useQuery({ queryKey: ["a11y"], queryFn: getA11yReports });
  const [open, setOpen] = useState<string | null>(null);
  const detail = useQuery({
    queryKey: ["a11y", open],
    queryFn: () => getA11yReport(open as string),
    enabled: open !== null,
  });
  const [err, setErr] = useState("");
  const download = async (id: string, host: string, format: "md" | "html" | "pdf") => {
    setErr("");
    try {
      const url = URL.createObjectURL(await exportA11yReport(id, format));
      const a = document.createElement("a");
      a.href = url;
      a.download = `kural-a11y-${host}-${id.slice(0, 8)}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setErr(reason(e));
    }
  };
  return (
    <div className="space-y-6">
      <Panel id="a11y-h" title="Accessibility reports">
        {list.isError ? (
          <p role="alert">{reason(list.error)}</p>
        ) : list.data?.length ? (
          <ul className="space-y-2">
            {list.data.map((r) => (
              <li key={r.id} className="rounded border p-2">
                <strong>{r.host}</strong> {r.url_path} · {TRIGGERS[r.trigger] ?? r.trigger} ·{" "}
                {r.axe_ran ? `${r.issues} issue(s)` : "automated checks did not run"}
                {r.skill_id && ` · ${r.skill_id}`}
                <span className="ml-2 space-x-2">
                  <button
                    type="button"
                    className={btn}
                    aria-expanded={open === r.id}
                    onClick={() => setOpen(open === r.id ? null : r.id)}
                  >
                    {open === r.id ? "Hide" : "Show"} report
                  </button>
                  {(["md", "html", "pdf"] as const).map((f) => (
                    <button
                      key={f}
                      type="button"
                      className={btn}
                      onClick={() => void download(r.id, r.host, f)}
                    >
                      Export {f.toUpperCase()}
                    </button>
                  ))}
                </span>
                {open === r.id && detail.data && (
                  <ul aria-label="Issues" className="mt-2 list-disc pl-6">
                    {detail.data.violations.map((v) => (
                      <li key={v.rule}>
                        <strong>{v.rule}</strong> ({v.impact}
                        {v.wcag.length > 0 && `, WCAG ${v.wcag.join(", ")}`}): {v.help}
                        {v.count > 0 && ` · ${v.count} element(s)`}
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p>No reports yet.</p>
        )}
        <Feedback ok="" err={err} />
      </Panel>
    </div>
  );
}
