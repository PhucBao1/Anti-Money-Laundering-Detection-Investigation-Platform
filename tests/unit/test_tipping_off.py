import pytest

from case_manager.tipping_off import violations


@pytest.mark.parametrize("text", [
    "Khách này nghi rửa tiền", "khach nay nghi RUA TIEN", "giao dịch đáng ngờ",
    "rửa\u200b tiền", "rửa-tiền", "đang điều\ntra khách này", "chuẩn bị nộp STR",
    "please check, suspicious transfers", "xem case_0123456789abcdef", "ĐIỀU TRA"])
def test_wording_that_reveals_the_case_is_found(text):
    assert violations(text)


@pytest.mark.parametrize("text", [
    "Nhờ gửi bản sao hợp đồng mua bán của khoản chuyển ngày 3/12",
    "Đề nghị chi nhánh bổ sung chứng từ nguồn tiền và thông tin nghề nghiệp của khách",
    "Please send the invoice for the transfer of 3 December", "strategy and structure"])
def test_ordinary_requests_pass(text):
    assert violations(text) == []
