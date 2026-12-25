import { buttonClass } from "@fincrime/ui";

export default function ForbiddenPage() {
  return (
    <div className="mx-auto max-w-lg py-16">
      <h1 className="text-xl font-semibold">Tài khoản này không xem được vụ rửa tiền</h1>
      <p className="mt-3 text-muted">
        Chỉ điều tra viên, người kiểm soát, đại diện pháp luật, quản lý phát hiện và kiểm toán được vào.
        Đăng nhập bằng tài khoản đúng vai, hoặc nhờ quản trị cấp vai.
      </p>
      <form action="/api/logout" method="post" className="mt-6"><button className={buttonClass.primary}>Đăng nhập tài khoản khác</button></form>
    </div>
  );
}
