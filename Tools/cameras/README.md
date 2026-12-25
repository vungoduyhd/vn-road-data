# Camera phạt nguội do công an công bố

Cả nước mà OpenStreetMap mới ghi được 43 camera tốc độ và 18 camera khác. Trong khi đó công an và các địa phương có công bố chỗ
đặt camera phạt nguội cố định, trên trang của họ và trên báo. Thư mục này gom các chỗ đó lại, để app nhắc bạn trước khi tới camera.

| Tệp | Nội dung |
|---|---|
| `vn_official.tsv` | Bảng camera, mỗi dòng một điểm. `Tools/build_vn_pack.py` đọc bảng này mỗi lần tạo gói dữ liệu. |
| `sources.tsv` | Mỗi danh sách lấy từ đâu: mã, tỉnh, cơ quan công bố, ngày, địa chỉ bài đăng. |
| `make_table.py` | Kiểm tra và xếp thứ tự hai tệp trên, ghép danh sách mới vào. |

## Danh sách lấy từ đâu

Cột `source` ghi mã danh sách và số thứ tự trong danh sách đó. Ví dụ `hanoi-1/23` là dòng 23 của danh sách `hanoi-1`. Tra
mã `hanoi-1` trong `sources.tsv` là thấy tỉnh, cơ quan công bố, ngày và địa chỉ. Bảng chỉ lấy tên nơi, số km,
hướng và giới hạn tốc độ. Loại camera cũng ghi đúng theo danh sách:

- `trafficCamera`: camera phạt nguội nói chung.
- `redLightCamera`: danh sách ghi là bắt lỗi vượt đèn đỏ.
- `speedCamera`: danh sách ghi là có đo tốc độ.

## Tìm vị trí bằng cách nào

Danh sách thường chỉ ghi tên đường hoặc số km, không ghi tọa độ. Vị trí trong bảng là dò trên bản đồ OpenStreetMap: chỗ
hai đường cắt nhau, chỗ có tên trên bản đồ, hoặc đo dọc theo đường từ các mốc đã biết tới số km trong danh sách. Nơi
nào không chắc trong khoảng 40 m thì bỏ ra, vì báo sai chỗ còn tệ hơn không báo. Vậy nên bảng có ít camera hơn các danh
sách gốc. Nút giao rất rộng có hai dòng cùng `source`, mỗi bên một điểm.

Cột `since` ghi camera có từ khi nào: danh sách có ghi thì theo danh sách, không thì lấy ngày công bố danh sách. Sau ngày đó
camera vẫn có thể bị dời đi hoặc lắp thêm. Cứ theo biển báo và đèn tín hiệu ngoài đường mà đi.

## Giấy phép

Vì vị trí tính ra từ đường của OpenStreetMap, bảng này là dữ liệu phái sinh và dùng theo giấy phép ODbL 1.0, giống cả gói
dữ liệu: (c) OpenStreetMap contributors, https://www.openstreetmap.org/copyright.

## Bớt một camera

Thêm dấu `#` vào đầu dòng của camera đó trong `vn_official.tsv`. Dòng có dấu `#` không vào app, lần sau ghép danh sách mới cũng
không hiện lại. Bỏ dấu `#` là bật lại. Dòng ghi chú (không phải camera) để ở đầu tệp, cũng bắt đầu bằng `#`.

Nên tắt cả những camera trên đường cao tốc cấm xe máy mà có đường gom chạy sát bên: khi chạy không có tuyến, app nhìn
rộng 45 m mỗi bên nên sẽ báo nhầm cho người đi trên đường gom. Camera ở làn cao tốc của Đại lộ Thăng Long đã được tắt vì
lý do đó.

## Thêm một camera

Mở `vn_official.tsv` bằng trình soạn văn bản thường (đừng dùng Excel, Excel hay tự đổi số và ngày). Thêm một dòng tám cột,
giữa hai cột là một phím Tab, cột không biết thì để trống:

```
kind	lat	lon	heading	limit	source	name	since
trafficCamera	21.02594	105.85168			rieng/1	Hàng Khay - Bà Triệu	2026-12-24
```

- `lat`, `lon`: mở openstreetmap.org, phóng to hết cỡ, kéo chỗ đặt camera vào giữa màn hình, hai số cuối của địa chỉ trang
  là hai số này. Lấy năm số sau dấu chấm. Đừng chép tọa độ từ Google Maps, điều khoản của Google không cho làm vậy.
- `heading`: hướng xe chạy mà camera theo dõi, 0 là bắc, 90 là đông, 180 là nam, 270 là tây. Camera nhìn cả hai chiều
  hoặc không rõ thì để trống.
- `limit`: giới hạn tốc độ (km/h), chỉ ghi khi biết chắc.
- `source`: camera tự thêm dùng mã `rieng` với số 1, 2, 3. Mã này không cần khai trong `sources.tsv`.
- `since`: ngày bạn thấy camera, viết năm-tháng-ngày.

## Sau khi sửa

```
python Tools/cameras/make_table.py
```

Lệnh này kiểm từng dòng, nói rõ dòng nào sai, rồi xếp lại thứ tự. Bảng đang dùng là bảng nằm trong kho công khai có quy trình
`datapack`: đẩy lên đó thì quy trình chạy ngay, vài phút sau là đăng xong. Điểm nào cách một camera đã có trên OpenStreetMap chưa
tới 40 m thì không thêm vào, để một camera không bị báo hai lần.

## Ghép cả một danh sách mới

```
python Tools/cameras/make_table.py --sources danh_sach.tsv bang_moi.tsv
```

`bang_moi.tsv` có các cột như `vn_official.tsv` (thiếu `since` thì lấy ngày của danh sách), `danh_sach.tsv` có các cột như
`sources.tsv`. Danh sách nào có trong `bang_moi.tsv` thì các dòng cũ của danh sách đó bị thay hết, còn các danh sách khác
và camera bạn tự thêm vẫn giữ nguyên.
