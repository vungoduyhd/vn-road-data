# Giới hạn tốc độ do cơ quan chức năng công bố

OpenStreetMap mới ghi số trên biển của khoảng một phần ba các đường lớn. Nhiều đường còn lại đã có số trong quyết định của sở,
của khu quản lý đường bộ, hoặc trên báo đăng lại quyết định đó. Thư mục này gom các số ấy lại. Chỗ nào OpenStreetMap chưa có số
thì gói dữ liệu lấy số ở đây. Có quyết định mới hạ tốc độ mà OpenStreetMap chưa kịp sửa thì cũng lấy số ở đây.

| Tệp | Nội dung |
|---|---|
| `vn_official.tsv` | Bảng giới hạn tốc độ, mỗi dòng một đoạn đường. `Tools/build_vn_pack.py` đọc bảng này mỗi lần tạo gói dữ liệu. |
| `sources.tsv` | Số lấy từ đâu: mã, loại nguồn, ngày đăng, địa chỉ bài. |

Cách tìm đường trên bản đồ nằm trong `Tools/published_limits.py`, đầu tệp có ghi rõ các quy tắc.

## Các cột

| Cột | Ý nghĩa |
|---|---|
| `road` | Tên đường. Có nhiều cách gọi thì viết hết, cách nhau bằng dấu `\|`. Có dấu hay không dấu, "Đường", "Phố", "Quốc lộ 1", "QL1" hay "QL.1A" đều hiểu như nhau. |
| `at` | Một điểm `vĩ độ,kinh độ` nằm trên đường nghĩa là cả con đường. Hai điểm, cách nhau một dấu cách, nghĩa là chỉ đoạn giữa hai điểm đó. |
| `cars` | Số cho ô tô (km/h), không có thì để trống. |
| `motorbikes` | Số cho xe máy, không có thì để trống. |
| `lanes` | `all`: mọi làn. `cars`: làn ô tô ở giữa. `motorbikes`: làn xe máy hoặc làn hỗn hợp phía ngoài. |
| `since` | Có hiệu lực từ khi nào: `2024-05-01`, `2024-05` hoặc `2024`. Nguồn không ghi thì lấy ngày đăng. |
| `until` | Ngày cuối cùng còn hiệu lực, chỉ ghi khi nguồn nói rõ (ví dụ thí điểm 6 tháng). |
| `wins` | `yes`: số này mới hơn số trên bản đồ nên được dùng thay. Để trống: bản đồ có số rồi thì theo bản đồ. |
| `source` | Mã nguồn và số thứ tự, ví dụ `tphcm-3/5`. Tra mã `tphcm-3` trong `sources.tsv`. |
| `stretch` | Đoạn nào, ghi như trong nguồn. |

## Số nào được dùng

- **Bình thường OpenStreetMap đứng trước.** Đoạn nào trên bản đồ đã có số cho loại xe đó thì giữ nguyên số trên bản đồ. Bảng này
  chỉ điền vào chỗ trống. Mỗi lần chạy, nhật ký ghi hai bên khớp nhau bao nhiêu km và lệch nhau ở đâu.
- **Dòng có `wins` là `yes` thì thay được số trên bản đồ, nhưng chỉ được hạ xuống, không bao giờ nâng lên.** Báo thấp hơn thì chỉ
  đi chậm một chút, báo cao hơn thì bị phạt. Mỗi dòng chỉ đổi số của loại xe ghi trong dòng, trên đúng đoạn đó. Trên bản đồ có ghi
  ngày người ta xem lại biển (`check_date:maxspeed` hoặc `survey:date`) mà sau ngày `since` thì vẫn theo bản đồ.
- Dòng có hai điểm thì chỉ tính đúng từ điểm này tới điểm kia. Dòng có một điểm thì tính cả con đường cùng tên nối liền với điểm
  đó. Đường trùng tên ở nơi khác không bị dính.
- Chỉ tính quốc lộ, đường tỉnh và các đường phố chính (từ `trunk` tới `tertiary` trên OpenStreetMap). Nhánh rẽ, đường nội bộ,
  đường nhỏ thì không. Đường gom, đường song hành, đường hai chiều chạy sát bên đường đôi cũng không, trừ khi cột `road` ghi đúng
  tên đường gom đó.
- Đường có làn xe máy vẽ riêng trên bản đồ thì số của `motorbikes` vào làn đó, số của `cars` vào các làn giữa. Đường không vẽ
  riêng thì cả hai số cùng nằm trên một đường, xe nào theo số của xe đó.
- Hai dòng cùng nói về một đoạn thì lấy dòng mới hơn. Cùng ngày thì lấy dòng có đoạn ngắn hơn, vì đó thường là chỗ ngoại lệ.
- Dòng không tìm thấy đường, dài quá 60 km, hoặc có số không thể có trên biển (xe máy ngoài 20 tới 90, ô tô ngoài 20 tới 120) thì
  bị bỏ qua và ghi tên trong nhật ký. Hơn một nửa số dòng không tìm thấy đường thì không đăng gói mới, giữ gói đang có.

## Khi nào ghi `yes` vào `wins`

Nhật ký có dòng `PUBLISHED LIMIT DOUBTFUL` nghĩa là số trong bảng khớp với bản đồ chưa tới ba phần tư số km so được. Một trong hai
bên sai hoặc đã cũ, nên phải xem lại từng dòng:

- Bảng mới hơn bản đồ (quyết định mới, báo mới, hoặc có người thấy biển) và số thấp hơn: ghi `yes`. Cho ô tô thì phải có quyết định
  ghi rõ ngày. Số cho ô tô và số cho xe máy không chắc như nhau thì tách làm hai dòng, dòng nào chắc mới ghi `yes`.
- Bản đồ mới hơn hoặc có nhiều nguồn nói giống bản đồ: tắt dòng đó.
- Chưa biết bên nào đúng: để trống. App vẫn theo số trên bản đồ, chỗ bản đồ chưa có số mới lấy số trong bảng.

`PUBLISHED LIMIT MUST NOT RAISE THE MAP` là chỗ một dòng `yes` có số cao hơn bản đồ: ở đó app vẫn dùng số của bản đồ.

## Thêm một dòng

Mở `vn_official.tsv` bằng trình soạn văn bản thường (đừng dùng Excel, Excel hay tự đổi số và ngày). Giữa hai cột là một phím Tab:

```
road	at	cars	motorbikes	lanes	since	until	wins	source	stretch
Võ Văn Kiệt	10.76797,106.70233 10.73452,106.63493		50	motorbikes	2017-01-21			tphcm-3/5	TP.HCM: hầm sông Sài Gòn - cầu Lò Gốm
```

1. Chỉ lấy số do cơ quan chức năng công bố, hoặc báo đăng lại đúng số đó. Chưa rõ thì đừng thêm: báo sai còn tệ hơn không báo.
2. Lấy tọa độ trên openstreetmap.org: phóng to hết cỡ, kéo điểm cần lấy vào giữa màn hình, hai số cuối của địa chỉ trang là hai số
   này. Đừng chép tọa độ từ Google Maps, điều khoản của Google không cho làm vậy.
3. Nguồn mới thì thêm một dòng vào `sources.tsv`.
4. Chạy bài kiểm tra: `cd Tools/tests`, rồi `python -X utf8 -B -m unittest test_limits`.

Muốn tắt một dòng thì thêm dấu `#` vào đầu dòng đó, bỏ dấu `#` là bật lại. Cuối bảng có một số dòng đang tắt, lý do ghi ở từng nhóm.

Thấy biển ngoài đường khác với app thì sửa thẳng trên [openstreetmap.org](https://www.openstreetmap.org) là tốt nhất. Đoạn đó đang có
dòng `yes` trong bảng này thì ghi thêm ngày xem biển vào `check_date:maxspeed`, app sẽ theo số vừa sửa.

## Giấy phép

Bảng chỉ ghi dữ kiện: tên đường, số, ngày, nguồn. Tọa độ tính từ đường của OpenStreetMap, nên bảng là dữ liệu phái sinh và dùng theo
giấy phép ODbL 1.0, giống cả gói dữ liệu: (c) OpenStreetMap contributors, https://www.openstreetmap.org/copyright.
