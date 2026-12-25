"use client";

import { buttonClass } from "@fincrime/ui";

/** Starts from the system's setting; the choice is kept in a cookie so the server renders it. */
export function ThemeButton() {
  return (
    <button
      type="button"
      className={buttonClass.secondary}
      onClick={() => {
        const root = document.documentElement;
        const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
        root.dataset.theme = dark ? "light" : "dark";
        document.cookie = `theme=${root.dataset.theme}; path=/; max-age=31536000; samesite=lax`;
      }}
    >
      Sáng / tối
    </button>
  );
}
