"use client";

import { buttonClass } from "@fincrime/ui";

export default function ErrorPage({ reset }: { reset: () => void }) {
  return (
    <div role="alert" className="py-16 text-center">
      <h1 className="text-xl font-semibold">Trang này gặp lỗi</h1>
      <p className="mt-2 mb-4 text-muted">Chưa có thay đổi nào bị mất ở phía hệ thống.</p>
      <button type="button" className={buttonClass.primary} onClick={reset}>Thử lại</button>
    </div>
  );
}
