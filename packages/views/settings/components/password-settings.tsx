"use client";

import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@multica/core/api";
import { useAuthStore } from "@multica/core/auth";
import { useConfigStore } from "@multica/core/config";
import { Input } from "@multica/ui/components/ui/input";
import { Label } from "@multica/ui/components/ui/label";
import { Button } from "@multica/ui/components/ui/button";
import { PasswordInput } from "../../auth/password-input";
import { useT } from "../../i18n";
import { SettingsSection, SettingsCard } from "./settings-layout";

const statusKey = ["password-status"];
const accountsKey = ["password-accounts"];

export function PasswordSettings() {
  const enabled = useConfigStore((s) => s.passwordLogin);
  const user = useAuthStore((s) => s.user);
  const { t } = useT("auth");
  const qc = useQueryClient();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [initialPassword, setInitialPassword] = useState("");
  const [target, setTarget] = useState("");
  const [temporaryPassword, setTemporaryPassword] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const status = useQuery({ queryKey: [...statusKey, user?.id], queryFn: () => api.passwordStatus(), enabled });
  const isAdmin = status.data?.isAdmin === true;
  const accounts = useQuery({ queryKey: [...accountsKey, user?.id], queryFn: () => api.listPasswordAccounts(), enabled: enabled && isAdmin });
  const mutation = useMutation({
    mutationFn: async (action: "change" | "create" | "reset") => {
      setMessage(""); setError("");
      if (action === "change") {
        if (newPassword !== confirmPassword) throw new Error(t(($) => $.password.mismatch));
        await api.changePassword(currentPassword, newPassword, confirmPassword);
        setCurrentPassword(""); setNewPassword(""); setConfirmPassword("");
        qc.clear();
        useAuthStore.getState().logout();
      } else if (action === "create") {
        const created = await api.createPasswordAccount(email, name, initialPassword);
        if (!created.id) throw new Error("Invalid account response");
        setInitialPassword(""); setEmail(""); setName("");
        setMessage(t(($) => $.password.created));
        await qc.invalidateQueries({ queryKey: accountsKey });
      } else {
        await api.resetPasswordAccount(target, temporaryPassword);
        setTemporaryPassword("");
        setMessage(t(($) => $.password.saved));
      }
    },
    onError: (err) => setError(err instanceof Error ? err.message : String(err)),
  });
  const submit = (action: "change" | "create" | "reset") => (event: FormEvent) => {
    event.preventDefault(); mutation.mutate(action);
  };
  if (!enabled) return null;
  return <SettingsSection title={t(($) => $.password.security)}>
    <SettingsCard>
      <div className="space-y-6 p-4">
        {status.isError && <p role="alert" className="text-body text-destructive">{String(status.error.message)}</p>}
        <p className="text-body text-muted-foreground">{t(($) => $.password.rules)}</p>
        <form onSubmit={submit("change")} className="space-y-3">
          <Label htmlFor="current-password">{t(($) => $.password.current)}</Label>
          <PasswordInput id="current-password" name="current-password" autoComplete="current-password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} required />
          <Label htmlFor="new-password">{t(($) => $.password.new)}</Label>
          <PasswordInput id="new-password" name="new-password" autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} required minLength={8} />
          <Label htmlFor="confirm-password">{t(($) => $.password.confirm)}</Label>
          <PasswordInput id="confirm-password" autoComplete="new-password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} required minLength={8} />
          <Button type="submit" disabled={mutation.isPending}>{t(($) => $.password.change)}</Button>
        </form>
        {isAdmin && <>
          <form onSubmit={submit("create")} className="space-y-3">
            <h3 className="text-title">{t(($) => $.password.create)}</h3>
            <Label htmlFor="account-email">{t(($) => $.password.email)}</Label>
            <Input id="account-email" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} required />
            <Label htmlFor="account-name">{t(($) => $.password.name)}</Label>
            <Input id="account-name" value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} />
            <Label htmlFor="initial-password">{t(($) => $.password.initial)}</Label>
            <PasswordInput id="initial-password" autoComplete="new-password" value={initialPassword} onChange={(e) => setInitialPassword(e.target.value)} required minLength={8} />
            <Button type="submit" disabled={mutation.isPending}>{t(($) => $.password.create)}</Button>
          </form>
          <form onSubmit={submit("reset")} className="space-y-3">
            <h3 className="text-title">{t(($) => $.password.accounts)}</h3>
            <p className="text-caption text-muted-foreground">{t(($) => $.password.reset_hint)}</p>
            {accounts.isError && <p role="alert">{accounts.error.message}</p>}
            <Label htmlFor="reset-account">{t(($) => $.password.email)}</Label>
            <select id="reset-account" className="w-full rounded-md border bg-background p-2 text-body" value={target} onChange={(e) => setTarget(e.target.value)} required>
              <option value="">—</option>
              {accounts.data?.filter((a) => a.id !== user?.id).map((a) => <option key={a.id} value={a.id}>{a.email} · {a.name}{a.isAdmin ? ` (${t(($) => $.password.admin)})` : ""}</option>)}
            </select>
            <Label htmlFor="temporary-password">{t(($) => $.password.initial)}</Label>
            <PasswordInput id="temporary-password" autoComplete="new-password" value={temporaryPassword} onChange={(e) => setTemporaryPassword(e.target.value)} required minLength={8} />
            <Button type="submit" disabled={!target || mutation.isPending}>{t(($) => $.password.reset)}</Button>
          </form>
        </>}
        {message && <p role="status" className="text-body">{message}</p>}
        {error && <p role="alert" className="text-body text-destructive">{error}</p>}
      </div>
    </SettingsCard>
  </SettingsSection>;
}
