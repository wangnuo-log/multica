"use client";

import { useEffect } from "react";
import { useAuthStore } from "@multica/core/auth";
import { Button } from "@multica/ui/components/ui/button";
import { useNavigation } from "../../navigation";
import { useT } from "../../i18n";
import { PasswordSettings } from "./password-settings";

// Account credentials must remain accessible before workspace membership.
export function PasswordAccountPage() {
  const user = useAuthStore((s) => s.user);
  const loading = useAuthStore((s) => s.isLoading);
  const navigation = useNavigation();
  const { t } = useT("auth");
  useEffect(() => {
    if (!loading && !user) navigation.replace("/login?next=%2Faccount");
  }, [loading, user, navigation]);
  if (loading || !user) return null;
  return <main className="h-full overflow-y-auto bg-background p-6">
    <div className="mx-auto max-w-xl space-y-6">
      <div className="flex items-center justify-between gap-3">
        <p className="truncate text-body">{user.email}</p>
        <Button variant="outline" onClick={() => navigation.push("/")}>{t(($) => $.common.back)}</Button>
      </div>
      <PasswordSettings />
    </div>
  </main>;
}
