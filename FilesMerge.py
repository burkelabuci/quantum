import csv
import tkinter as tk
from tkinter import filedialog, messagebox

# File 1 columns: Point, Time (s), AIN1 (V)
# File 2 columns: [inch], Mean
# Output columns:  Point, Time (s), Mean, AIN1 (V)  -> saved over file 2


def select_file(title):
    path = filedialog.askopenfilename(
        title=title,
        filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
    return path


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = [row for row in csv.reader(f) if row]
    header, data = rows[0], rows[1:]
    return header, data


def main():
    root = tk.Tk()
    root.withdraw()

    file1 = select_file("Select the AIN1 file (Point, Time, AIN1)")
    if not file1:
        return
    file2 = select_file("Select the MFE file (inch, Mean)")
    if not file2:
        return

    _, data1 = read_rows(file1)
    _, data2 = read_rows(file2)

    if len(data1) != len(data2):
        messagebox.showerror(
            "Row count mismatch",
            f"File 1 has {len(data1)} rows, file 2 has {len(data2)} rows.\n"
            "Merge by row order needs equal row counts.")
        return

    merged = [["Point", "Time (s)", "Mean", "AIN1 (V)"]]
    for r1, r2 in zip(data1, data2):
        merged.append([r1[0], r1[1], r2[1], r1[2]])

    with open(file2, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(merged)

    messagebox.showinfo(
        "Done",
        f"Merged {len(data1)} rows.\nSaved over:\n{file2}")


if __name__ == "__main__":
    main()