import { linkClass } from "@fincrime/ui";
import Link from "next/link";

export default function NotFound() {
  return (
    <div className="py-16 text-center">
      <h1 className="text-xl font-semibold">Không tìm thấy</h1>
      <p className="mt-2 text-muted">Mã có thể gõ sai. <Link href="/cases" className={`${linkClass} underline`}>Về hàng đợi</Link></p>
    </div>
  );
}
