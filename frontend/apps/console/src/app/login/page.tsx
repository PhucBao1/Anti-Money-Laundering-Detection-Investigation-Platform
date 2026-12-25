import { SignInRedirect } from "@fincrime/auth/client";
import { buttonClass } from "@fincrime/ui";

type Query = Promise<Record<string, string | string[] | undefined>>;

/** Only paths of this site, so a crafted link cannot send someone elsewhere after signing in. */
function safePath(value: string | string[] | undefined): string {
  const path = Array.isArray(value) ? value[0] : value;
  return path && /^\/(?![/\\])/.test(path) ? path : "/";
}

export default async function LoginPage({ searchParams }: { searchParams: Query }) {
  const query = await searchParams;
  return (
    <div className="mx-auto max-w-md px-4 py-24 text-center">
      <h1 className="text-xl font-semibold">FinCrime Console</h1>
      {query.error ? (
        <>
          <p role="alert" className="my-4 text-crit">Đăng nhập không thành công. Thử lại, nếu vẫn lỗi thì báo quản trị.</p>
          <a className={buttonClass.primary} href="/login">Đăng nhập lại</a>
        </>
      ) : (
        <>
          <p className="mt-3 text-muted">Đang chuyển tới trang đăng nhập…</p>
          <SignInRedirect callbackUrl={safePath(query.callbackUrl)} />
        </>
      )}
    </div>
  );
}
