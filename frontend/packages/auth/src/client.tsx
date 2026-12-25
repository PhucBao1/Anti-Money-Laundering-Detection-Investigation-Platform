"use client";

import { signIn } from "next-auth/react";
import { useEffect } from "react";

/** Goes straight to Keycloak. */
export function SignInRedirect({ callbackUrl }: { callbackUrl: string }) {
  useEffect(() => {
    void signIn("keycloak", { callbackUrl });
  }, [callbackUrl]);
  return null;
}
