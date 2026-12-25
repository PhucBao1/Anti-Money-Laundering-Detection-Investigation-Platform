"""Turn a case into numbered facts. Code writes every number; the model only refers to them.

A fact reads "Nhận {so_lan} lần" with `so_lan` kept apart. The model is shown the filled-in text
and answers with `{E3.so_lan}`, so a figure in an answer is always one the platform computed.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from fincrime_core.contracts.alert import RING_RULE, Alert
from case_manager import deadlines, lakehouse, parties, store
from case_manager.assistant.masking import Masker
from case_manager.parties import canonical

MAX_ALERTS = 8
MAX_ACCOUNTS = 3
HISTORY = 1000
# As many new partners as this, within so many days, is a sign by itself. Ten is the number the
# scoring rules use for one hour; planted schemes spread the same thing over days.
NEW_PARTNERS = 10
NEW_PARTNER_DAYS = 5
CURRENCY = {
    "US Dollar": "USD", "Euro": "EUR", "Yuan": "CNY", "Yen": "JPY", "UK Pound": "GBP",
    "Rupee": "INR", "Ruble": "RUB", "Swiss Franc": "CHF", "Australian Dollar": "AUD",
    "Canadian Dollar": "CAD", "Mexican Peso": "MXN", "Brazil Real": "BRL", "Saudi Riyal": "SAR",
    "Shekel": "ILS", "Bitcoin": "BTC"}
KIND = {"Corporation": "công ty", "Partnership": "công ty hợp danh",
        "Sole Proprietorship": "hộ kinh doanh", "Individual": "cá nhân",
        "Country": "cơ quan nhà nước", "Direct": "khách trực tiếp"}
PAYMENT = {"wire": "chuyển khoản", "ach": "thanh toán bù trừ", "cheque": "séc",
           "credit card": "thẻ tín dụng", "cash": "tiền mặt", "bitcoin": "Bitcoin",
           "reinvestment": "tái đầu tư"}

# Rule -> the sentence, its numbers, and how each is written.
RULES = {
    "SCATTER_10": ("chuyển cho {so_nguoi} tài khoản khác nhau trong một giờ",
                   {"so_nguoi": "distinct_receivers_1h"}),
    "SCATTER_5": ("chuyển cho {so_nguoi} tài khoản khác nhau trong một giờ",
                  {"so_nguoi": "distinct_receivers_1h"}),
    "GATHER_10": ("nhận tiền từ {so_nguoi} tài khoản khác nhau trong một giờ",
                  {"so_nguoi": "distinct_senders_1h"}),
    "LAYERING_CROSS_BANK": ("{ty_le} giao dịch trong một giờ đi sang ngân hàng khác, trên {so_lan} lần",
                            {"ty_le": "cross_bank_ratio_1h", "so_lan": "tx_count_1h"}),
    "BURST_COUNT": ("chuyển {so_lan} lần trong một giờ", {"so_lan": "tx_count_1h"}),
    "BURST_VOLUME": ("chuyển tổng cộng {tong_tien} đơn vị tiền trong một giờ",
                     {"tong_tien": "total_amount_1h"}),
    "NEW_ACCOUNT_LARGE": ("chưa từng chuyển tiền đi, lần đầu đã chuyển {so_tien}",
                          {"so_tien": "amount_paid"}),
    "SELF_LOOP_FX": ("tự chuyển cho mình và đổi loại tiền", {}),
}


@dataclass
class Fact:
    id: str
    kind: str                              # transfer, rule, ring, customer, history, ...
    text: str                              # with {name} where `values[name]` belongs
    values: dict[str, str] = field(default_factory=dict)
    alerts: list[str] = field(default_factory=list)
    transactions: list[str] = field(default_factory=list)
    typology: str | None = None
    basis: str | None = None
    # Typed by a person outside the platform. Never a reason to change how the model works.
    untrusted: bool = False

    def filled(self) -> str:
        return re.sub(r"\{(\w+)\}", lambda m: self.values[m[1]], self.text)


@dataclass
class CaseFile:
    """What the facts are made from. The evaluation builds these from files, without a database."""

    alerts: list[Alert]
    party: dict
    histories: dict[str, dict] = field(default_factory=dict)      # account -> account_history()
    past_cases: list[dict] = field(default_factory=list)
    answers: list[dict] = field(default_factory=list)
    documents: list[dict] = field(default_factory=list)


def number(value: float, digits: int = 2) -> str:
    text = f"{value:,.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.translate(str.maketrans(",.", ".,"))


def money(amount: float | None, currency: str | None) -> str:
    if amount is None:
        return "không rõ số tiền"
    digits = 6 if currency == "Bitcoin" else 2
    return f"{number(amount, digits)} {CURRENCY.get(currency, currency or '')}".strip()


def percent(share: float) -> str:
    return f"{number(share * 100, 1)}%"


def when(at: datetime | str) -> str:
    at = datetime.fromisoformat(at) if isinstance(at, str) else at
    return at.astimezone(deadlines.VIETNAM).strftime("%H:%M %d/%m/%Y")


def load(row: dict, dsn: str = None, history: bool = True) -> CaseFile:
    """Read everything about the case. Missing transfer history leaves a gap, not an error."""
    alerts = store.alerts_of(row["case_id"], dsn)
    party = parties.profile(row["party_id"], dsn)
    histories = {}
    for account in dict.fromkeys(canonical(a.subject_node) for a in alerts):
        if not history or len(histories) == MAX_ACCOUNTS:
            break
        try:
            histories[account] = lakehouse.account_history(account, limit=HISTORY)
        except lakehouse.Unavailable:
            break
    with store.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT question, answer FROM information_requests WHERE case_id = %s"
                    " AND answer IS NOT NULL ORDER BY answered_at", (row["case_id"],))
        answers = [{"question": q, "answer": a} for q, a in cur.fetchall()]
    past = [c for c in party["cases"] if c["case_id"] != row["case_id"] and c["outcome"]]
    return CaseFile(alerts, party, histories, past, answers)


def fingerprint(file: CaseFile) -> str:
    """Changes when an alert, a branch's answer or a past case is added."""
    parts = [sorted(a.alert_id for a in file.alerts), file.answers,
             sorted(c["case_id"] for c in file.past_cases)]
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:16]


def facts(file: CaseFile, masker: Masker) -> list[Fact]:
    """Number the evidence, most telling first. Customer data in it is already masked."""
    found: list[Fact] = []

    def add(kind: str, text: str, prefix: str = "E", **fields) -> None:
        count = sum(f.id.startswith(prefix) for f in found)
        found.append(Fact(f"{prefix}{count + 1}", kind, text, **fields))

    party = file.party
    customer = masker.customer(party["party_id"], party.get("name"))
    accounts = [masker.account(a) for a in party.get("accounts", [])]
    alerts = file.alerts[:MAX_ALERTS]

    for alert in alerts:
        if alert.ring:
            text, values = _ring(alert, masker)
            add("ring", text, values=values, typology="CYCLE", basis="28.2",
                alerts=[alert.alert_id],
                transactions=alert.ring.get("transfers") or [alert.transaction_id])
    for fact in _rules(alerts, masker):
        add("rule", **fact)
    for alert in alerts:
        # A ring already describes its transfers.
        if alert.ring:
            continue
        add("transfer", f"{masker.account(alert.sender_node)} chuyển {{so_tien}} cho "
                        f"{masker.account(alert.receiver_node)} lúc {{luc}} bằng "
                        f"{PAYMENT.get(alert.payment_format, 'hình thức không rõ')}",
            values={"so_tien": money(alert.amount_paid, alert.pay_currency),
                    "luc": when(alert.event_time or alert.decided_at)},
            alerts=[alert.alert_id], transactions=[alert.transaction_id])
    if len(file.alerts) > MAX_ALERTS:
        add("coverage", "Vụ việc có {tong} cảnh báo; ở đây chỉ nêu {neu} cảnh báo điểm cao nhất",
            values={"tong": str(len(file.alerts)), "neu": str(MAX_ALERTS)})

    kind = KIND.get(party.get("kind"), "không rõ loại khách")
    add("customer", f"{customer} là {kind}, có {{so_tai_khoan}} tài khoản tại các ngân hàng",
        values={"so_tai_khoan": str(max(len(accounts), 1))})
    for account, history in file.histories.items():
        for direction, text, values, transactions in _new_partners(account, history, masker):
            many = int(values["doi_tac_moi"]) >= NEW_PARTNERS
            add("new_partners", text, values=values, transactions=transactions,
                typology=direction if many else None, basis="28.2" if many else None)
        strangers = _first_dealings(account, history, alerts)
        if strangers:
            add("first_dealing", "{lan_dau} trên {tat_ca} giao dịch bị cảnh báo là với tài khoản "
                                 f"mà {masker.account(account)} chưa từng giao dịch trước đó",
                values={"lan_dau": str(len(strangers)), "tat_ca": str(len(alerts))},
                transactions=strangers)
        for text, values, transactions in _history(account, history, alerts, masker):
            add("history", text, values=values, transactions=transactions)
    for alert in alerts:
        if alert.model_risk is not None:
            add("model", "Model chấm giao dịch cao điểm nhất của vụ này rủi ro hơn {hon} "
                         "giao dịch khác; đây là ý kiến của model, không phải sự kiện",
                values={"hon": percent(alert.model_risk)}, alerts=[alert.alert_id])
            break
    if file.past_cases:
        cleared = sum(c["outcome"] == "false_positive" for c in file.past_cases)
        reported = sum(c["outcome"] in ("escalated", "confirmed_laundering")
                       for c in file.past_cases)
        add("past_cases", f"{customer} từng có {{so_vu}} vụ việc đã xong: {{khong}} vụ kết luận "
                          "không đáng ngờ, {bao_cao} vụ đã báo cáo",
            values={"so_vu": str(len(file.past_cases)), "khong": str(cleared),
                    "bao_cao": str(reported)})
    for item in file.answers:
        add("branch_answer", "Chi nhánh được hỏi: {hoi} Chi nhánh trả lời: {dap}",
            values={"hoi": _quote(masker, item["question"]),
                    "dap": _quote(masker, item["answer"])}, untrusted=True)
    for text in _gaps(file):
        add("gap", text)
    for document in file.documents:
        add("document", "Theo {nguon}, trang {trang}: {noi_dung}", prefix="D",
            values={"nguon": document["source"], "trang": document["pages"],
                    "noi_dung": document["text"][:400]})
    return found


def _quote(masker: Masker, text: str) -> str:
    # No braces, or typed text could pass for a reference to a fact.
    return masker.mask_free_text(re.sub(r"[{}<>]", " ", text))[:1500]


def _ring(alert: Alert, masker: Masker) -> tuple[str, dict]:
    ring = alert.ring
    accounts = [masker.account(node) for node in ring["accounts"]]
    currencies = ring.get("currencies") or [alert.pay_currency] * len(ring["amounts"])
    if ring["hops"] == 2:
        shape = f"{accounts[0]} và {accounts[1]} chuyển tiền qua lại cho nhau, {{so_buoc}} lần chuyển"
    else:
        shape = (f"Tiền đi một vòng rồi quay về {accounts[-1]} sau {{so_buoc}} lần chuyển "
                 f"({' → '.join(accounts)})")
    text = (f"{shape}, qua {{so_ngan_hang}} ngân hàng. Gửi đi {{gui_di}}, "
            "nhận về {nhan_ve}, từ {bat_dau} tới {ket_thuc}")
    banks = {canonical(node).split("_")[0] for node in ring["accounts"]}
    values = {"so_buoc": str(ring["hops"]), "so_ngan_hang": str(len(banks)),
              "gui_di": money(ring["amounts"][0], currencies[0]),
              "nhan_ve": money(ring["amounts"][-1], currencies[-1]),
              "bat_dau": when(ring["opened"]),
              "ket_thuc": when(alert.event_time or alert.decided_at)}
    earlier = next((hit.evidence.get("earlier_dealings") for hit in alert.rule_hits
                    if hit.rule_id == RING_RULE), None)
    if earlier is not None:
        text += (". Trước vòng này, các cặp trong vòng chưa từng giao dịch với nhau" if not earlier
                 else ". Trước vòng này, các cặp trong vòng đã giao dịch với nhau {lan_truoc} lần")
        values["lan_truoc"] = str(earlier)
    return text, values


def _rules(alerts: list[Alert], masker: Masker) -> list[dict]:
    """One fact per rule and account, with the largest values it fired on."""
    from fincrime_core.rules import BUILT_IN

    basis = {rule.rule_id: rule.basis for rule in BUILT_IN.rules}
    groups: dict[tuple, list] = {}
    for alert in alerts:
        for hit in alert.rule_hits:
            if hit.rule_id != RING_RULE:
                node = alert.receiver_node if hit.typology == "GATHER" else alert.sender_node
                groups.setdefault((hit.rule_id, canonical(node)), []).append((alert, hit))
    facts = []
    for (rule_id, node), hits in groups.items():
        if rule_id == "SCATTER_5" and ("SCATTER_10", node) in groups:
            continue
        sentence, fields = RULES.get(rule_id, (hits[0][1].description, {}))
        values = {}
        for name, key in fields.items():
            largest = max(float(hit.evidence.get(key) or 0) for _, hit in hits)
            values[name] = percent(largest) if key.endswith("_ratio_1h") else number(largest)
        text = f"{masker.account(node)} {sentence}"
        if len(hits) > 1:
            text += ". Việc này lặp lại ở {so_canh_bao} cảnh báo"
            values["so_canh_bao"] = str(len(hits))
        facts.append({"text": text, "values": values, "typology": hits[0][1].typology,
                      "basis": basis.get(rule_id),
                      "alerts": [alert.alert_id for alert, _ in hits],
                      "transactions": [alert.transaction_id for alert, _ in hits]})
    return facts


def _with_others(history: dict) -> list[dict]:
    """Oldest first, without transfers from an account to itself."""
    return sorted((t for t in history["transfers"]
                   if canonical(t["src_node"]) != canonical(t["dst_node"])),
                  key=lambda t: t["event_time"])


def _new_partners(account: str, history: dict, masker: Masker):
    """Accounts dealt with for the first time in the last days, each direction apart."""
    transfers = _with_others(history)
    if not transfers:
        return
    since = transfers[-1]["event_time"] - timedelta(days=NEW_PARTNER_DAYS)
    earlier = [t for t in transfers if t["event_time"] <= since]
    # With nothing before, everybody is new and it says nothing.
    if not earlier:
        return
    known = {canonical(node) for t in earlier for node in (t["src_node"], t["dst_node"])}
    name = masker.account(account)
    for direction, own, other, verb in (
            ("GATHER", "dst_node", "src_node", "nhận tiền từ"),
            ("SCATTER", "src_node", "dst_node", "chuyển tiền cho")):
        fresh = [t for t in transfers if t["event_time"] > since
                 and canonical(t[own]) == account and canonical(t[other]) not in known]
        partners = {canonical(t[other]) for t in fresh}
        if partners:
            yield (direction, f"Trong năm ngày tính tới giao dịch cuối, {name} {verb} "
                              "{doi_tac_moi} tài khoản chưa từng giao dịch trước đó",
                   {"doi_tac_moi": str(len(partners))}, [t["transaction_id"] for t in fresh[:50]])


def _first_dealings(account: str, history: dict, alerts: list[Alert]) -> list[str]:
    """The flagged transfers with an account this one had never dealt with."""
    first: dict[str, str] = {}
    for transfer in _with_others(history):
        ends = {canonical(transfer["src_node"]), canonical(transfer["dst_node"])}
        for partner in ends - {account}:
            first.setdefault(partner, transfer["transaction_id"])
    return [a.transaction_id for a in alerts if a.transaction_id in first.values()]


def _history(account: str, history: dict, alerts: list[Alert], masker: Masker):
    transfers = _with_others(history)
    if not transfers:
        return
    name = masker.account(account)
    sent = [t for t in transfers if canonical(t["src_node"]) == account]
    received = [t for t in transfers if canonical(t["dst_node"]) == account]
    values = {"gui": str(len(sent)), "nhan": str(len(received)),
              "nguoi_nhan": str(len({t["dst_node"] for t in sent})),
              "nguoi_gui": str(len({t["src_node"] for t in received})),
              "tu": when(transfers[0]["event_time"]), "den": when(transfers[-1]["event_time"])}
    limit = " (chỉ tính các giao dịch gần nhất tra được)" if len(transfers) >= HISTORY else ""
    yield (f"Từ {{tu}} đến {{den}}, {name} gửi {{gui}} lần cho {{nguoi_nhan}} tài khoản và nhận "
           f"{{nhan}} lần từ {{nguoi_gui}} tài khoản{limit}", values, [])

    totals = [(side, _totals(rows)) for side, rows in (("nhận", received), ("gửi", sent)) if rows]
    if totals:
        yield (f"{name} " + ", ".join(f"{side} tổng cộng {{{key}}}" for (side, _), key in
                                      zip(totals, ("tong_mot", "tong_hai"))),
               dict(zip(("tong_mot", "tong_hai"), (total for _, total in totals))), [])

    passed = _passed_on(received, sent)
    if received and sent:
        yield (f"Trong {{nhan}} lần nhận, có {{chuyen_tiep}} lần {name} chuyển đi một khoản gần "
               "bằng, cùng loại tiền, trong vòng ba ngày sau đó",
               {"nhan": str(len(received)), "chuyen_tiep": str(len(passed))},
               [t["transaction_id"] for t in passed[:20]])

    partners = Counter(t["dst_node"] for t in sent) + Counter(t["src_node"] for t in received)
    regular = [n for n in partners.values() if n >= 3]
    yield (f"{{so_quen}} trên {{tat_ca}} đối tác của {name} đã giao dịch từ ba lần trở lên, "
           "chiếm {ty_le} số giao dịch",
           {"so_quen": str(len(regular)), "tat_ca": str(len(partners)),
            "ty_le": percent(sum(regular) / sum(partners.values()))}, [])

    amounts = {a.transaction_id: a for a in alerts if a.amount_paid}
    for alert in amounts.values():
        same = [t["amount"] for t in sent if t["pay_currency"] == alert.pay_currency
                and t["transaction_id"] != alert.transaction_id]
        if canonical(alert.sender_node) == account and len(same) >= 5:
            smaller = sum(amount < alert.amount_paid for amount in same) / len(same)
            yield (f"Khoản bị cảnh báo lớn hơn {{ty_le}} các lần gửi khác của {name} "
                   "bằng cùng loại tiền", {"ty_le": percent(smaller)}, [alert.transaction_id])
            break


def _totals(rows: list[dict]) -> str:
    sums: Counter = Counter()
    for row in rows:
        sums[row["pay_currency"]] += float(row["amount"])
    return " và ".join(money(total, currency) for currency, total in sums.most_common(3))


def _passed_on(received: list[dict], sent: list[dict]) -> list[dict]:
    """Incoming transfers followed by one of about the same size going out."""
    unused, matched = list(sent), []
    for incoming in received:
        for i, outgoing in enumerate(unused):
            wait = outgoing["event_time"] - incoming["event_time"]
            if (timedelta(0) <= wait <= timedelta(days=3)
                    and outgoing["pay_currency"] == incoming["pay_currency"]
                    and abs(outgoing["amount"] - incoming["amount"]) <= 0.05 * incoming["amount"]):
                matched.append(incoming)
                del unused[i]
                break
    return matched


def _gaps(file: CaseFile) -> list[str]:
    """What the platform knows it does not know."""
    gaps = ["Không có thông tin về nghề nghiệp, thu nhập hay mục đích giao dịch của khách"]
    if not file.histories:
        gaps.append("Chưa tra được lịch sử giao dịch của các tài khoản trong vụ này")
    if file.party.get("provisional"):
        gaps.append("Tài khoản chưa khớp với hồ sơ khách hàng nào")
    if any(alert.missing_features for alert in file.alerts):
        gaps.append("Lúc chấm điểm, một phần dữ liệu đầu vào của model không đọc được")
    if not file.answers:
        gaps.append("Chưa có trả lời nào của chi nhánh về khách này")
    return gaps
