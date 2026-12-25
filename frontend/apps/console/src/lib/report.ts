/** Words of Mẫu 01 the console adds to what the service sends as codes. */

// Summaries, not the wording of the law. Clauses without one show their number only.
const CLAUSE: Record<string, string> = {
  "28.1": "doanh số thay đổi đột ngột, tiền vào ra nhanh",
  "28.2": "nhiều lần chuyển nhỏ giữa nhiều tài khoản trong thời gian ngắn",
  "28.5": "bỗng nhận khoản tiền lớn khác thường",
  "28.13": "tài khoản cá nhân dùng cho tổ chức hoặc người khác",
  "28.14": "thiết bị, địa chỉ mạng thay đổi bất thường",
};

export const CLAUSES = [
  ...Array.from({ length: 14 }, (_, i) => `28.${i + 1}`), ...Array.from({ length: 8 }, (_, i) => `27.${i + 1}`), "own_sign",
];

export function clauseText(clause: string): string {
  if (clause === "own_sign") return "Dấu hiệu do ngân hàng tự xác định";
  const [article, number] = clause.split(".");
  return `Khoản ${number} Điều ${article}${CLAUSE[clause] ? `: ${CLAUSE[clause]}` : ""}`;
}

export const CRIMES = ["rửa tiền", "lừa đảo chiếm đoạt tài sản", "tổ chức đánh bạc", "trốn thuế", "chưa xác định"];

export const DIRECTION: Record<string, string> = {
  in: "Tiền vào", out: "Tiền ra", internal: "Giữa các tài khoản của khách", between_others: "Giữa các bên khác",
};

export const CUSTOMER_GAP: Record<string, string> = {
  customer_file: "hồ sơ khách", identity_document: "giấy tờ định danh", address: "địa chỉ",
  occupation: "nghề nghiệp hoặc ngành kinh doanh", beneficial_owner: "chủ sở hữu hưởng lợi",
};
