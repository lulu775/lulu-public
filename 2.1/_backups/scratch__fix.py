# -*- coding: utf-8 -*-
"""修复：① corpus_convert.py 加编码探测 ② 用正确编码重转小黄鸡（GB18030 而非 utf-8+replace）
教训：小黄鸡 .conv 是旧编码，用 utf-8 + errors=replace 硬读会产生
"寰堟槑" 这种"看着像汉字、其实全是乱码"的行——闸门拦不住，因为它们确实是合法汉字。"""
import io
import os
import random
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
B = r"D:\AI大模型\自适应\2.1"

# ① 转换器加编码探测
p = os.path.join(B, "corpus_convert.py")
s = io.open(p, encoding="utf-8").read()
old = '''def from_file(path):
    try:
        raw = io.open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return []'''
new = '''def read_text(path):
    """编码探测：先 UTF-8 严格读，失败再 GB18030（中文老语料常见）。
    教训：小黄鸡 .conv 是旧编码，utf-8+replace 会读出"寰堟槑"这类乱码，
    它们本身是合法汉字，闸门拦不住——所以必须在"读"这一步就正确。"""
    data = open(path, "rb").read()
    for enc in ("utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def from_file(path):
    try:
        raw = read_text(path)
    except OSError:
        return []'''
assert old in s, "corpus_convert.py 锚点没找到"
io.open(p, "w", encoding="utf-8").write(s.replace(old, new, 1))
print("  ✓ corpus_convert.py 已加编码探测")

# ② 用正确编码重转小黄鸡
src = os.path.join(B, "corpus", "xiaohuangji50w_fenciA.conv")
dst = os.path.join(B, "corpus", "xiaohuangji_sent.txt")
data = open(src, "rb").read()
used, text = "utf-8", None
for enc in ("utf-8", "gb18030"):
    try:
        text = data.decode(enc)
        used = enc
        break
    except UnicodeDecodeError:
        continue
if text is None:
    text = data.decode("utf-8", errors="replace")
    used = "utf-8(replace)"
n = 0
with io.open(dst, "w", encoding="utf-8") as o:
    for line in text.splitlines():
        line = line.strip()
        if not line or line == "E" or not line.startswith("M "):
            continue
        s2 = "".join(line[2:].split("/")).strip()
        if len(s2) >= 2:
            o.write(s2 + "\n")
            n += 1
        if n >= 300000:
            break
print(f"  ✓ 重转完成（编码={used}）：{n} 句")
lines = io.open(dst, encoding="utf-8").read().splitlines()
random.seed(5)
print("  样例:", " ｜ ".join(random.sample(lines, 6)))
