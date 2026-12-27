# Dữ liệu cảnh báo đường bộ Việt Nam

Một tệp nhỏ dùng cho ứng dụng chỉ đường, không có mạng vẫn dùng được, mỗi giờ tự cập nhật theo OpenStreetMap. Kho này chỉ có dữ
liệu và công cụ tạo ra dữ liệu đó:

- **Điểm cảnh báo**, khoảng 17.300 điểm: đường ngang đường sắt, gờ giảm tốc, đèn tín hiệu, trạm thu phí, biển dừng, chỗ nguy
  hiểm, camera. Giao lộ rộng có vài điểm đèn, nên đi bên nào của đường cũng gặp.
- **Giới hạn tốc độ** của khoảng 46.000 đoạn đường, gần như đều lấy số ghi trên OpenStreetMap: gần hết các đường cao tốc, khoảng
  một phần ba quốc lộ và đường chính, rất ít đường nhỏ. Đường nào ô tô và xe máy có số khác nhau thì ghi riêng từng loại xe. Vài
  đường OpenStreetMap chưa có số, hoặc chưa kịp sửa theo quyết định hạ tốc độ mới, thì lấy số cơ quan chức năng đã công bố, xem
  `Tools/limits/README.md`.
- **Biển cấm rẽ trái, rẽ phải, đi thẳng, quay đầu** và biển chỉ cho đi một hướng, khoảng 3.400 biển. Biển nào cũng ghi rõ cấm
  xe gì, cấm giờ nào. Hơn một nửa không cấm xe máy.
- **851 vị trí camera phạt nguội** do công an và các địa phương công bố. Muốn biết danh sách nào lấy từ đâu, ngày nào thì xem
  `Tools/cameras/sources.tsv`.

Hai địa chỉ tải về, không bao giờ đổi:

| Tệp | Địa chỉ |
|---|---|
| Toàn bộ, khoảng 4,9 MB | `https://github.com/vungoduyhd/vn-road-data/releases/download/datapack-latest/vn.wnpack` |
| Chỉ phần vừa đổi, nhiều nhất 150 KB | `https://github.com/vungoduyhd/vn-road-data/releases/download/datapack-latest/vn.wnchanges` |

## Dữ liệu đúng tới đâu

Dữ liệu chỉ để tham khảo. OpenStreetMap do cộng đồng đóng góp nên có chỗ thiếu, có chỗ cũ. Danh sách camera thường chỉ ghi tên
đường hoặc số km, nên vị trí phải dò trên bản đồ, chưa ai ra tận nơi kiểm tra. Cứ theo biển báo và đèn tín hiệu ngoài đường mà đi.

Thấy giới hạn tốc độ, biển cấm rẽ hoặc gờ giảm tốc sai thì sửa thẳng trên [openstreetmap.org](https://www.openstreetmap.org):
một, hai giờ sau là có ở đây. Camera phạt nguội thì sửa trong `Tools/cameras/vn_official.tsv`, cách làm ở
`Tools/cameras/README.md`.

## Kho này chạy thế nào

Quy trình `datapack` chạy mỗi giờ một lần. Mỗi tuần lấy dữ liệu Việt Nam của
[Geofabrik](https://download.geofabrik.de/asia/vietnam.html) làm gốc, rồi mỗi giờ ghép thêm những gì cộng đồng vừa sửa trên
OpenStreetMap. Khi công cụ được sửa để lấy thêm loại dữ liệu mới thì cũng lấy lại bản gốc. Tệp mới được kiểm từng dòng rồi so
với tệp đang đăng: số điểm, số đoạn đường, số biển cấm rẽ, hoặc riêng một loại nào trong đó mà giảm quá 25% thì không đăng. Bước
nào không đạt thì giữ nguyên tệp đang đăng, giờ sau làm lại.

GitHub hay bỏ qua lịch hẹn giờ, nên mỗi lượt tự gọi lượt sau: xong việc thì chờ 55 phút rồi mở lượt mới, một giờ sau nữa thì kiểm
tra xem lượt đó còn chạy không. Thời gian chờ là "wait timer" của môi trường `next-hour` (Settings, Environments). Ai chép kho này
về dùng riêng thì phải tạo môi trường đó trước. Vẫn phải giữ lịch hẹn giờ: các lượt đang nối nhau mà bị đứt thì nhờ lịch đó mới
chạy lại, và GitHub chỉ gửi email báo lỗi cho lượt chạy theo lịch.

| Đường dẫn | Nội dung |
|---|---|
| `.github/workflows/datapack.yml` | Quy trình mỗi giờ |
| `Tools/hourly.py` | Ghép dữ liệu mỗi giờ rồi đăng |
| `Tools/build_vn_pack.py` | Tạo tệp dữ liệu. Định dạng ghi ở đầu mã |
| `Tools/turn_signs.py` | Đọc biển cấm rẽ trên OpenStreetMap: ở đâu, cấm xe gì, giờ nào |
| `Tools/published_limits.py` | Tìm trên bản đồ những đoạn đường có số do cơ quan chức năng công bố |
| `Tools/pack_changes.py` | Tạo phần vừa đổi. Định dạng cũng ghi ở đầu mã |
| `Tools/cameras/` | Bảng camera phạt nguội và nguồn của từng danh sách |
| `Tools/limits/` | Bảng giới hạn tốc độ do cơ quan chức năng công bố và nguồn của từng số |
| `Tools/tests/` | Bài kiểm tra. Sửa công cụ hoặc bảng camera thì phải đạt hết mới được đăng |
| `first/vn.wnpack` | Bản đầu tiên. Lúc đầu, phần vừa đổi được so với bản này |
| `history.tsv` | Mỗi tuần một dòng: số điểm và số đoạn đường |

## Giấy phép

Dữ liệu: © những người đóng góp cho OpenStreetMap, giấy phép
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/), xem
<https://www.openstreetmap.org/copyright>. Các tệp dữ liệu và bảng camera là dữ liệu phái sinh nên cũng theo giấy phép đó: ai
dùng thì ghi nguồn, ai sửa rồi phát hành thì để cùng giấy phép.

## In English

Road alert points, posted speed limits and the signs that forbid a turn, for Vietnam, kept as fresh as OpenStreetMap: a weekly
start from Geofabrik's extract, then the hourly changes of OpenStreetMap. The enforcement cameras that the police and the
provinces of Vietnam publish are in it as well, located on OpenStreetMap, and so are speed limits that the road authorities have
published, on roads where the map has none or where an order has lowered it since. The two addresses above never change: the
whole file, and only what is new. The formats are described at the top of `Tools/build_vn_pack.py` and `Tools/pack_changes.py`.
For information only: the signs on the road always count. Data © OpenStreetMap contributors, Open Database License 1.0.
