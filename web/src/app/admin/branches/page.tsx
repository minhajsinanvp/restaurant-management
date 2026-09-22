"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminAction } from "@/components/admin/AdminAction";
import { AdminShell } from "@/components/admin/AdminShell";
import { api, ApiError } from "@/lib/admin/api";
import { getSession, setBranchId } from "@/lib/admin/session";
import { useAdminSession } from "@/lib/admin/useAdminSession";

type Branch = {
  id: string;
  code: string;
  name: string;
  address: string;
  is_default: boolean;
  is_active: boolean;
};

export default function BranchesPage() {
  const router = useRouter();
  const session = useAdminSession();
  const [rows, setRows] = useState<Branch[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");

  const load = useCallback(async () => {
    try {
      const list = await api<Branch[]>("/branches/?all=1");
      setRows(list);
      const active = list.filter((b) => b.is_active);
      const current = getSession().branchId;
      const currentStillOk = active.find((b) => b.id === current);
      const pick =
        currentStillOk?.id ||
        active.find((b) => b.is_default)?.id ||
        active[0]?.id ||
        null;
      if (pick) {
        setBranchId(pick);
        setActiveId(pick);
      } else {
        setBranchId(null);
        setActiveId(null);
      }
      setError(null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace("/admin/login");
        return;
      }
      setError(err instanceof ApiError ? err.message : "Load failed");
    }
  }, [router]);

  useEffect(() => {
    if (!session.ready) return;
    if (!session.token) {
      router.replace("/admin/login");
      return;
    }
    void load();
  }, [load, router, session.ready, session.token]);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await api("/branches/", {
        method: "POST",
        body: {
          code: code.trim(),
          name: name.trim() || code.trim(),
          address: address.trim(),
        },
      });
      setCode("");
      setName("");
      setAddress("");
      setNote("Branch created");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Create failed");
    } finally {
      setBusy(false);
    }
  }

  async function makeDefault(id: string) {
    setBusy(true);
    setError(null);
    try {
      await api(`/branches/${id}/default/`, { method: "POST", body: {} });
      setBranchId(id);
      setActiveId(id);
      setNote("Default set · now working this branch (reload Tables to see floor)");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Update failed");
    } finally {
      setBusy(false);
    }
  }

  async function setActive(id: string, is_active: boolean) {
    setBusy(true);
    setError(null);
    try {
      await api(`/branches/${id}/`, {
        method: "PATCH",
        body: { is_active },
      });
      if (!is_active && getSession().branchId === id) {
        setBranchId(null);
        setActiveId(null);
      }
      setNote(
        is_active
          ? "Branch activated"
          : "Branch deactivated — hidden from POS; tap Use on another shop",
      );
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Update failed");
    } finally {
      setBusy(false);
    }
  }

  function selectWorking(id: string) {
    setBranchId(id);
    setActiveId(id);
    setNote("Working this shop now — open Tables / Inventory (refresh if already open)");
  }

  return (
    <AdminShell>

      <p className="muted">
        Same login for every shop. Tap <strong>Use</strong> to work that outlet
        (tables / stock). Inactive rows stay listed so you can Activate again —
        they do not appear on POS.
      </p>
      {error ? <div className="error">{error}</div> : null}
      {note ? <p className="muted">{note}</p> : null}

      <div className="admin-split">
        <section className="panel">
          <h2>Locations ({rows.length})</h2>
          {rows.length === 0 ? (
            <p className="muted">No branches</p>
          ) : (
            <ul className="lines">
              {rows.map((b) => (
                <li key={b.id}>
                  <span>
                    <strong>{b.name}</strong>
                    <span className="muted">
                      {" "}
                      · {b.code}
                      {b.is_default ? " · default" : ""}
                      {!b.is_active ? " · inactive" : ""}
                      {activeId === b.id ? " · working" : ""}
                      {b.address ? ` · ${b.address}` : ""}
                    </span>
                  </span>
                  <span style={{ display: "flex", gap: "0.35rem", flexWrap: "wrap" }}>
                    {b.is_active ? (
                      <AdminAction
                        type="button"
                        className="btn btn-primary"
                        disabled={busy}
                        onClick={() => selectWorking(b.id)}
                        icon="check"
                        label={`Use · ${b.name}`}
                      />
                    ) : null}
                    {!b.is_default && b.is_active ? (
                      <AdminAction
                        type="button"
                        className="btn btn-secondary"
                        disabled={busy}
                        onClick={() => void makeDefault(b.id)}
                        icon="star"
                        label={`Set default · ${b.name}`}
                      />
                    ) : null}
                    {b.is_active && !b.is_default ? (
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => void setActive(b.id, false)}
                        icon="power"
                        label={`Deactivate · ${b.name}`}
                      />
                    ) : null}
                    {!b.is_active ? (
                      <AdminAction
                        type="button"
                        className="btn btn-ghost"
                        disabled={busy}
                        onClick={() => void setActive(b.id, true)}
                        icon="power"
                        label={`Activate · ${b.name}`}
                      />
                    ) : null}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="panel">
          <h2>New branch</h2>
          <form onSubmit={onCreate}>
            <div className="field">
              <label htmlFor="bcode">Code</label>
              <input
                id="bcode"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="koramangala"
                required
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="bname">Name</label>
              <input
                id="bname"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Koramangala"
                disabled={busy}
              />
            </div>
            <div className="field">
              <label htmlFor="baddr">Address</label>
              <input
                id="baddr"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                disabled={busy}
              />
            </div>
            <AdminAction
              type="submit"
              className="btn btn-primary"
              disabled={busy}
              icon="plus"
              label="Create branch"
            />
          </form>
        </section>
      </div>


    </AdminShell>
  );
}
