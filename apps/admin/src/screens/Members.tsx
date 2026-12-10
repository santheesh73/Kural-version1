import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { getMembers, setMember, type ForgeRole, type Lang } from "../api";
import { Feedback, Panel, btnPrimary, reason } from "./ui";

const ROLES: ForgeRole[] = ["contributor", "reviewer", "maintainer"];
const LANGS: [Lang, string][] = [
  ["ta", "Tamil"],
  ["en", "English"],
  ["ml", "Malayalam"],
  ["te", "Telugu"],
  ["kn", "Kannada"],
];
const input = "w-full rounded border px-2 py-1";

/** Admins add members and set roles. Roles are read from the database on every request,
 *  so a change applies at once; the API asks for a fresh passkey check first. */
export function Members() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["members"], queryFn: getMembers });
  const [userId, setUserId] = useState("");
  const [handle, setHandle] = useState("");
  const [roles, setRoles] = useState<ForgeRole[]>(["contributor"]);
  const [langs, setLangs] = useState<Lang[]>(["ta"]);
  const [ok, setOk] = useState("");
  const [err, setErr] = useState("");

  const toggle = <T,>(xs: T[], x: T, on: boolean) => (on ? [...xs, x] : xs.filter((y) => y !== x));
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setOk("");
    setErr("");
    try {
      await setMember(userId.trim(), { handle, roles, languages: langs });
      setOk(`Saved ${handle}.`);
      await qc.invalidateQueries({ queryKey: ["members"] });
    } catch (x) {
      setErr(x instanceof DOMException ? "The passkey prompt was closed." : reason(x));
    }
  };
  const edit = (m: { user_id: string; handle: string; roles: ForgeRole[]; languages: Lang[] }) => {
    setUserId(m.user_id);
    setHandle(m.handle);
    setRoles(m.roles);
    setLangs(m.languages);
  };
  return (
    <div className="space-y-6">
      <Panel id="members-h" title="Members">
        {list.isError ? (
          <p role="alert">{reason(list.error)}</p>
        ) : list.data?.length ? (
          <table className="w-full text-left">
            <caption className="sr-only">Forge members</caption>
            <thead>
              <tr>
                <th scope="col">Handle</th>
                <th scope="col">Roles</th>
                <th scope="col">Review languages</th>
                <th scope="col">
                  <span className="sr-only">Edit</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {list.data.map((m) => (
                <tr key={m.user_id}>
                  <td>{m.handle}</td>
                  <td>{m.roles.join(", ") || "none (removed)"}</td>
                  <td>{m.languages.join(", ")}</td>
                  <td>
                    <button
                      type="button"
                      className="rounded border px-3 py-1"
                      onClick={() => edit(m)}
                    >
                      Edit {m.handle}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>No members yet.</p>
        )}
      </Panel>
      <Panel id="member-edit-h" title="Add or change a member">
        <form onSubmit={(e) => void save(e)} className="space-y-2">
          <label className="block">
            Account id (from the person's Kural profile)
            <input value={userId} onChange={(e) => setUserId(e.target.value)} className={input} />
          </label>
          <label className="block">
            Handle (shown instead of their name; lower case, 3–32)
            <input value={handle} onChange={(e) => setHandle(e.target.value)} className={input} />
          </label>
          <fieldset>
            <legend className="font-semibold">Roles</legend>
            {ROLES.map((r) => (
              <label key={r} className="mr-4">
                <input
                  type="checkbox"
                  checked={roles.includes(r)}
                  onChange={(e) => setRoles(toggle(roles, r, e.target.checked))}
                />{" "}
                {r}
              </label>
            ))}
          </fieldset>
          <fieldset>
            <legend className="font-semibold">Languages they may review</legend>
            {LANGS.map(([c, n]) => (
              <label key={c} className="mr-4">
                <input
                  type="checkbox"
                  checked={langs.includes(c)}
                  onChange={(e) => setLangs(toggle(langs, c, e.target.checked))}
                />{" "}
                {n}
              </label>
            ))}
          </fieldset>
          <button type="submit" className={btnPrimary} disabled={!userId || !handle}>
            Save member
          </button>
        </form>
        <Feedback ok={ok} err={err} />
      </Panel>
    </div>
  );
}
