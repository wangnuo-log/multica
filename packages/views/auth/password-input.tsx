"use client";

import { useState, type ComponentProps } from "react";
import { Eye, EyeOff } from "@multica/ui/icons";
import { Input } from "@multica/ui/components/ui/input";
import { Button } from "@multica/ui/components/ui/button";
import { useT } from "../i18n";

export function PasswordInput(props: ComponentProps<typeof Input>) {
  const [visible, setVisible] = useState(false);
  const { t } = useT("auth");
  return <div className="flex gap-2">
    <Input {...props} type={visible ? "text" : "password"} />
    <Button type="button" variant="outline" size="icon" disabled={props.disabled}
      aria-label={visible ? t(($) => $.password.hide) : t(($) => $.password.show)}
      aria-pressed={visible} onClick={() => setVisible(!visible)}>
      {visible ? <EyeOff aria-hidden className="size-4" /> : <Eye aria-hidden className="size-4" />}
    </Button>
  </div>;
}
