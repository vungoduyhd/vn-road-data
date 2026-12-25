# Dữ liệu cảnh báo đường bộ Việt Nam

Một tệp nhỏ cho ứng dụng chỉ đường dùng được cả khi không có mạng, tự cập nhật mỗi giờ theo OpenStreetMap:

- **Điểm cảnh báo**, khoảng 14.800 điểm: đường ngang đường sắt, gờ giảm tốc, đèn tín hiệu, trạm thu phí, biển dừng, chỗ nguy
  hiểm, camera.
- **Giới hạn tốc độ** của khoảng 44.500 đoạn đường có ghi số trên OpenStreetMap: gần hết đường cao tốc, khoảng một phần ba
  quốc lộ và đường chính, rất ít đường nhỏ.
- **822 vị trí camera phạt nguội** do công an và các địa phương công bố. Từng danh sách lấy từ đâu, ngày nào:
  `Tools/cameras/sources.tsv`.

Hai địa chỉ không đổi:

| Tệp | Địa chỉ |
|---|---|
| Cả tệp, khoảng 4,5 MB | `https://github.com/vungoduyhd/vn-road-data/releases/download/datapack-latest/vn.wnpack` |
| Chỉ phần vừa đổi, nhiều nhất 150 KB | `https://github.com/vungoduyhd/vn-road-data/releases/download/datapack-latest/vn.wnchanges` |

## Đúng tới đâu

Dữ liệu chỉ để tham khảo. OpenStreetMap do cộng đồng ghi, có chỗ thiếu và có chỗ cũ. Danh sách camera thường chỉ ghi tên đường
hoặc số km, nên vị trí được dò trên bản đồ, chưa điểm nào được kiểm tra tại chỗ. Biển báo và đèn tín hiệu trên đường luôn là
căn cứ.

Thấy giới hạn tốc độ hoặc gờ giảm tốc sai thì sửa thẳng trên [openstreetmap.org](https://www.openstreetmap.org): một, hai giờ
sau là có ở đây. Camera phạt nguội thì sửa trong `Tools/cameras/vn_official.tsv`, cách làm ở `Tools/cameras/README.md`.

## Kho này chạy thế nào

Quy trình `datapack` chạy mỗi giờ một lần. Mỗi tuần nó lấy bản trích Việt Nam của
[Geofabrik](https://download.geofabrik.de/asia/vietnam.html) làm gốc, rồi mỗi giờ ghép thêm những gì cộng đồng vừa sửa trên
OpenStreetMap. Tệp mới được kiểm từng dòng và so với tệp đang đăng: số điểm, số điểm của một loại hoặc số đoạn đường ít hơn quá
25% thì không đăng. Có bước nào không đạt thì tệp đang đăng được giữ nguyên, giờ sau làm tiếp.

Lịch hẹn giờ của GitHub bỏ phần lớn lượt, nên mỗi lượt chạy tự gọi lượt sau: làm xong thì chờ 55 phút rồi khởi động lượt mới,
thêm một giờ nữa thì ngó lại xem lượt đó còn chạy không. Khoảng chờ là "wait timer" của môi trường `next-hour` (Settings,
Environments). Ai chép kho này về dùng riêng thì tạo môi trường đó trước. Lịch hẹn giờ vẫn cần: nó nối lại khi chuỗi này đứt, và
chỉ lượt hẹn giờ hỏng thì GitHub mới gửi thư báo.

| Đường dẫn | Nội dung |
|---|---|
| `.github/workflows/datapack.yml` | Quy trình mỗi giờ |
| `Tools/hourly.py` | Ghép từng giờ và đăng |
| `Tools/build_vn_pack.py` | Dựng tệp. Định dạng của tệp được mô tả ở đầu mã |
| `Tools/pack_changes.py` | Phần vừa đổi. Định dạng cũng ở đầu mã |
| `Tools/cameras/` | Bảng camera phạt nguội và nguồn của từng danh sách |
| `Tools/tests/` | Bài kiểm tra. Công cụ hoặc bảng camera vừa đổi thì phải đạt hết rồi mới được đăng |
| `first/vn.wnpack` | Bản đầu tiên. Phần vừa đổi lúc đầu được ghi so với bản này |
| `history.tsv` | Mỗi tuần một dòng: số điểm và số đoạn đường |

## Giấy phép

Dữ liệu: © những người đóng góp cho OpenStreetMap, giấy phép
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/), xem
<https://www.openstreetmap.org/copyright>. Các tệp dữ liệu và bảng camera là dữ liệu phái sinh nên cũng theo giấy phép đó: ai
dùng thì ghi nguồn, ai sửa rồi phát hành thì để cùng giấy phép.

## In English

Road alert points and posted speed limits for Vietnam, kept as fresh as OpenStreetMap: a weekly start from Geofabrik's extract,
then the hourly changes of OpenStreetMap. The enforcement cameras that the police and the provinces of Vietnam publish are in
it as well, located on OpenStreetMap. The two addresses above never change: the whole file, and only what is new. The formats
are described at the top of `Tools/build_vn_pack.py` and `Tools/pack_changes.py`. For information only: the signs on the road
always count. Data © OpenStreetMap contributors, Open Database License 1.0.
