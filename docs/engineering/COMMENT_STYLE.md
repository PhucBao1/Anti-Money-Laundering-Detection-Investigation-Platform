# Quy tắc viết comment

Comment và docstring viết bằng tiếng Anh, ngắn, và nói **vì sao**. Code tự nói **làm gì**.

## Để gì ở đâu

| Nội dung | Chỗ để |
|---|---|
| Ràng buộc đang có hiệu lực, vi phạm là sai | Comment ngay cạnh code |
| Lý do thiết kế, số đo, phương án đã loại | [DESIGN_NOTES.md](DESIGN_NOTES.md) |
| Chuyện đã xảy ra: lỗi cũ, cách tìm ra, kết quả từng lần chạy | Mô tả commit và [WORKLOG.md](../WORKLOG.md) |

## Giữ, viết lại, hay xóa

- **Giữ:** nhìn trước tương lai, thứ tự bắt buộc, sự kiện gửi trùng, bảo mật, đơn vị, giới hạn tài nguyên, chỗ code trông lạ nhưng cố ý.
- **Xóa:** kể lại dòng code bên dưới, tiêu đề trang trí `=====`, code bị comment lại, "trước đây sai ở chỗ…".
- **Sửa ngay:** comment trái với code, hoặc nhắc file không còn tồn tại.

## Độ dài (quy ước riêng của repo)

- Docstring của module: 1–5 dòng.
- Docstring của hàm: một câu bắt đầu bằng động từ ("Return…", "Open…"), thêm ràng buộc nếu có.
- Docstring của test: chỉ viết khi tên test chưa đủ rõ, tối đa 2 dòng.
- Comment: 1–4 dòng, rộng tối đa 100 ký tự.
- Khối trên 6 dòng chỉ dùng cho hướng dẫn chạy lệnh hoặc đặc tả định dạng dữ liệu.
- `TODO:` phải kèm link hoặc mã việc.

## Ví dụ

```python
# Không nên: kể chuyện
# The first version of this capped at 10 and cut off, by exactly one hop, the ring it existed
# to find. We only noticed when the real ring came back empty.

# Nên: nói ràng buộc
# A 12-hop ring has an 11-hop return path.
RETURN_PATH_HOPS = 11
```

## Nguồn

[PEP 8](https://peps.python.org/pep-0008/) ·
[PEP 257](https://peps.python.org/pep-0257/) ·
[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html) ·
[Google, hướng dẫn review code](https://google.github.io/eng-practices/review/reviewer/looking-for.html) ·
[Google, mô tả thay đổi](https://google.github.io/eng-practices/review/developer/cl-descriptions.html)
