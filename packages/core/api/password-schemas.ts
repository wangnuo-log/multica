import { z } from "zod";
import { UserSchema } from "./schemas";

export const PasswordLoginSchema = z.object({
  token: z.string().min(1),
  user: UserSchema,
});
export const PasswordStatusSchema = z.object({
  enabled: z.boolean().catch(false),
  is_admin: z.boolean().catch(false),
});
export const PasswordAccountsSchema = z.array(z.object({
  id: z.string().uuid(),
  email: z.string(),
  name: z.string(),
  is_admin: z.boolean().catch(false),
}));

export type PasswordAccountWire = z.infer<typeof PasswordAccountsSchema>[number];
