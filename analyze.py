import pandas as pd
import matplotlib.pyplot as plt

# Đọc dữ liệu từ file CSV đã crawl
df = pd.read_csv("steam_top100_sorted.csv")

# Xử lý cột genre
all_genres = df['genre'].dropna().str.split(',').explode().str.strip()

# Đếm số lần xuất hiện của từng thể loại
genre_counts = all_genres.value_counts()

# Lấy top 15 thể loại phổ biến nhất
top_genres = genre_counts.head(15)

# Nhận xét
print("=== Nhận xét thống kê thể loại game trong Top 100 Steam ===")
most_popular = genre_counts.index[0]
count_most = genre_counts.iloc[0]
least_popular = genre_counts.index[-1]
count_least = genre_counts.iloc[-1]

print(f"👉 Thể loại phổ biến nhất: {most_popular} ({count_most} game).")
print(f"👉 Thể loại ít xuất hiện nhất: {least_popular} ({count_least} game).")
print(f"👉 Tổng số thể loại khác nhau: {len(genre_counts)}.")
print("👉 Top 5 thể loại phổ biến nhất:")
print(genre_counts.head(5))

# Vẽ biểu đồ
plt.figure(figsize=(10, 6))
ax = top_genres.plot(kind='bar', color='skyblue', edgecolor='black')

plt.title("Top 15 thể loại game phổ biến trong Top 100 Steam")
plt.xlabel("Thể loại")
plt.ylabel("Số lượng game")
plt.xticks(rotation=45, ha='right')

# Hiển thị số lượng trên đầu cột
for p in ax.patches:
    ax.annotate(
        str(int(p.get_height())),
        (p.get_x() + p.get_width() / 2, p.get_height()),
        ha='center', va='bottom',
        xytext=(0, 3), textcoords='offset points'
    )

plt.tight_layout()
plt.savefig("genre_count_chart.png", dpi=300)
plt.show()