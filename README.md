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
- **Biển tốc độ, biển bắt đầu và hết khu đông dân cư do người dùng ứng dụng NaviTap ghi lại.** Đi ngang tấm biển thì họ bấm chọn
  đúng con số trên biển. Chỉ biển của người đã đồng ý góp mới có ở đây. Mỗi biển có vị trí, hướng đi, con số, ghi cho xe máy hay
  ô tô và đã được gửi về trong mấy ngày khác nhau. Không có tên, không có ngày giờ, không có gì cho biết ai đã ghi. Danh sách này
  mỗi tuần làm mới một lần, vào 0 giờ thứ Hai, gồm các biển gửi về tới hết thứ Bảy trước đó, nên có biển phải hơn một tuần sau
  mới thấy ở đây. Làm mới theo tuần thì không ai so các bản với nhau mà biết được người ghi đi qua đó ngày nào.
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

Biển do người dùng NaviTap ghi cũng chưa ai ra tận nơi kiểm tra. Biển nào được gửi về trong nhiều ngày thì đáng tin hơn.

Thấy giới hạn tốc độ, biển cấm rẽ hoặc gờ giảm tốc sai thì sửa thẳng trên [openstreetmap.org](https://www.openstreetmap.org):
một, hai giờ sau là có ở đây. Camera phạt nguội thì sửa trong `Tools/cameras/vn_official.tsv`, cách làm ở
`Tools/cameras/README.md`.

## Kho này chạy thế nào

Quy trình `datapack` chạy mỗi giờ một lần. Mỗi tuần lấy dữ liệu Việt Nam của
[Geofabrik](https://download.geofabrik.de/asia/vietnam.html) làm gốc, rồi mỗi giờ ghép thêm những gì cộng đồng vừa sửa trên
OpenStreetMap. Khi công cụ được sửa để lấy thêm loại dữ liệu mới thì cũng lấy lại bản gốc. Tệp mới được kiểm từng dòng rồi so
với tệp đang đăng: số điểm, số đoạn đường, số biển cấm rẽ, hoặc riêng một loại nào trong đó mà giảm quá 25% thì không đăng. Bước
nào không đạt thì giữ nguyên tệp đang đăng, giờ sau làm lại.

Danh sách biển do người dùng NaviTap ghi mỗi tuần mới có bản mới, nhưng giờ nào cũng lấy lại, vì biển sai đã bị xóa thì phải mất
ngay. Dòng nào ghi sai, biển nào cách đường quá 25 m hoặc không đúng hướng của con đường thì bỏ. Hai đường chạy sát nhau, như làn
xe máy cạnh đường lớn, thì biển thuộc về đường gần hơn, nhưng đường nào trên bản đồ đã có đúng số đó thì được tính gần thêm 8 m, vì
vị trí ghi hay lệch vài mét. Người ta thường bấm khi đã đi qua biển một đoạn, nên cùng một chiều đường, trong vòng 400 m mà ghi
cùng một số thì gộp thành một biển, đặt ở chỗ được ghi nhiều ngày nhất, có nhiều chỗ ngang nhau thì lấy chỗ gặp trước. Cùng một
chiều đường mà trong vòng 60 m có hai số khác nhau cho cùng loại xe thì giữ số được ghi nhiều ngày hơn, ngang nhau thì giữ số thấp
hơn.

Giờ nào không lấy được danh sách đó thì dùng lại danh sách gần nhất, tối đa 14 ngày. Có thêm hơn 1.000 biển mới mà lại nhiều hơn
gấp ba lần số biển mới của lần trước thì cũng vậy, chờ có người xem rồi mới lấy, nhưng biển nào không còn trong danh sách mới thì
vẫn bỏ ngay.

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
| `Tools/rider_signs.py` | Lấy danh sách biển do người dùng NaviTap ghi, bỏ dòng sai và biển không nằm bên đường nào, gộp các lần ghi cùng một biển |
| `Tools/cameras/` | Bảng camera phạt nguội và nguồn của từng danh sách |
| `Tools/limits/` | Bảng giới hạn tốc độ do cơ quan chức năng công bố và nguồn của từng số |
| `Tools/tests/` | Bài kiểm tra. Sửa công cụ hoặc bảng camera thì phải đạt hết mới được đăng |
| `first/vn.wnpack` | Bản đầu tiên. Lúc đầu, phần vừa đổi được so với bản này |
| `history.tsv` | Mỗi tuần một dòng: số điểm và số đoạn đường |

## Giấy phép

Dữ liệu: © những người đóng góp cho OpenStreetMap, giấy phép
[Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/), xem
<https://www.openstreetmap.org/copyright>. Các tệp dữ liệu và bảng camera là dữ liệu phái sinh nên cũng theo giấy phép đó: ai
dùng thì ghi nguồn, ai sửa rồi phát hành thì để cùng giấy phép. Biển do người dùng NaviTap ghi cũng phát hành theo giấy phép
này, họ đã đồng ý trước khi góp.

## In English

Road alert points, posted speed limits and the signs that forbid a turn, for Vietnam, kept as fresh as OpenStreetMap: a weekly
start from Geofabrik's extract, then the hourly changes of OpenStreetMap. The enforcement cameras that the police and the
provinces of Vietnam publish are in it as well, located on OpenStreetMap, and so are speed limits that the road authorities have
published, on roads where the map has none or where an order has lowered it since. The two addresses above never change: the
whole file, and only what is new. The formats are described at the top of `Tools/build_vn_pack.py` and `Tools/pack_changes.py`.
For information only: the signs on the road always count. Data © OpenStreetMap contributors, Open Database License 1.0.

Speed limit signs, and the signs where a built up area begins or ends, that riders of the app NaviTap have written down are in it,
too (the S lines): only from riders who have said yes to that, without a name, a day or a time, or anything else that tells who it
was. Their list changes once a week: at midnight before Monday in Vietnam it takes in what was sent up to the Saturday before. For now
every one of them is written as seen on two days at most, however often it came, so the app shows them as estimates and never above a
number of the map. They are published under the same licence as the rest.
