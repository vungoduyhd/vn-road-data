# Đường có hay không có dải phân cách giữa

Luật tính tốc độ theo dải phân cách giữa: trong khu đông dân cư, đường có dải phân cách cứng được chạy 60, đường hai chiều
không có dải phân cách chỉ 50. Bản đồ OpenStreetMap vẽ nhiều đường có dải phân cách thành một nét, nên app không biết. Bảng này
ghi lại những đường mà báo hoặc cơ quan nhà nước đã viết rõ là có hay không có. `Tools/road_kinds.py` đọc bảng mỗi lần tính lại
tệp `vn.wnroads`.

| Cột | Ý nghĩa |
|---|---|
| `road` | Tên hoặc số của đường, như trên bản đồ (`Đường tỉnh 743A`, `Quốc lộ 50`). |
| `from_lat`, `from_lon`, `to_lat`, `to_lon` | Hai đầu của đoạn. Cả con đường thì để trống hai ô `to` và ghi `reach_m`. |
| `reach_m` | Tính cho cả con đường tên đó trong bán kính này quanh điểm đầu, theo mét. |
| `median` | `yes` là có dải phân cách giữa, `no` là không có. |
| `seen` | Ngày bài báo thấy như vậy. |
| `source` | Địa chỉ bài báo. |

Bảng chỉ áp dụng cho đường mà bản đồ vẽ thành một nét cho cả hai chiều. Đường đã vẽ thành hai nét thì theo bản đồ.

Đừng chép tọa độ hay hình ảnh từ Google Maps, điều khoản của Google không cho làm vậy. Lấy tọa độ trên openstreetmap.org. Sửa bảng
bằng trình soạn văn bản thường, giữa hai cột là một phím Tab. Muốn bỏ một dòng thì thêm dấu `#` vào đầu dòng.
