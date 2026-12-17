"""
文本 / 字幕 → 分段工具（可配置选项版）

输入：SRT / VTT / TXT 文件，或直接粘贴文本。
输出：TXT（可选：去除时间轴、保留/不保留换行、按词数分段、段落序号、分 Part）。

- 去除时间轴（默认开启）：删除序号/时间轴；不勾选＝按纯文本处理。
- 换行处理（默认不保留换行）：
    保留换行＝输出保留原有换行；
    不保留换行＝合并为一行（空格连接）。
- 按词数分段（中/英/日文句子识别，无标点时按"块/段"当一句）。
双击运行弹出选项窗口；带参数运行（右键/发送到）使用上次保存的选项。
"""

import json
import re
import sys
import tkinter as tk

from pathlib import Path
from tkinter import filedialog, messagebox


# ============================================================
# 一、全局设置
# ============================================================

PARAGRAPHS_PER_GROUP = 20     # 自动分 Part 时，每个 Part 的基准段数
MIN_LAST_GROUP_SIZE = 15      # 自动分 Part 时，余数达到该值才单独成 Part

DEFAULT_OPTIONS = {
    "strip_time": True,      # 去除时间轴
    "keep_newlines": False,  # 保留换行（False=不保留换行/合并，True=保留换行）
    "segment": True,         # 按词数分段
    "number": True,          # 段落前加序号
    "parts": True,           # 分成 Part
    "target_words": 100,     # 每段目标字/词数
    "num_parts": 0,          # Part 数量，0 = 自动
}

CONFIG_PATH = Path(__file__).resolve().with_name("srt2text_config.json")

# 常见称谓 / 机构缩写（统一小写、不带点）
TITLE_ABBREVIATIONS = {
    "mr", "mrs", "ms", "miss",
    "dr", "prof", "rev", "hon",
    "sr", "jr",
    "gen", "gov", "sgt", "col",
    "capt", "cmdr", "lt",
    "st", "mt",
    "etc", "inc", "ltd", "co",
    "vs", "approx", "dept", "est",
    "fig", "vol",
}

# 带点的常见缩写
OTHER_ABBREVIATIONS = {
    "e.g", "i.e", "a.m", "p.m",
    "ph.d", "m.d",
}

# 句末标点（半角 + 全角 + 省略号）
SENTENCE_ENDERS = ".!?。！？．…"

CLOSING_CHARACTERS = "\"'”’)]}」』】》〉"
OPENING_CHARACTERS = "\"'“‘([{「『【《〈"

TIMESTAMP_PATTERN = re.compile(
    r"^\s*"
    r"\d{1,}:\d{2}:\d{2}[,.]\d{3}"
    r"\s*-->\s*"
    r"\d{1,}:\d{2}:\d{2}[,.]\d{3}"
    r"(?:\s+.*)?$"
)


# ============================================================
# 二、CJK 字符判断
# ============================================================

def is_cjk(char):
    cp = ord(char)
    return (
        0x4E00 <= cp <= 0x9FFF or   # CJK 统一表意文字
        0x3400 <= cp <= 0x4DBF or   # CJK 扩展 A
        0x3040 <= cp <= 0x30FF or   # 平假名 / 片假名
        0xAC00 <= cp <= 0xD7AF or   # 谚文
        0xFF66 <= cp <= 0xFF9D      # 半角片假名
    )


# ============================================================
# 三、文件编码读取
# ============================================================

def read_text_file(file_path):
    data = Path(file_path).read_bytes()

    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig")
    if data.startswith(b"\xff\xfe"):
        return data.decode("utf-16")
    if data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")

    for encoding in ("utf-8", "cp1252", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue

    return data.decode("latin-1")


# ============================================================
# 四、去除时间轴（保留换行）
# ============================================================

def strip_timestamps(text):
    """仅删除序号与时间轴，保留正文换行结构。"""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out = []

    for line in lines:
        s = line.strip()

        if s == "WEBVTT":
            continue

        if TIMESTAMP_PATTERN.match(s):
            if out and out[-1].strip().isdigit():
                out.pop()
            continue

        out.append(line.rstrip())

    joined = "\n".join(out)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip("\n")


# ============================================================
# 五、合并换行（空格连接）
# ============================================================

def merge_lines(text):
    return re.sub(r"\s+", " ", text).strip()


# ============================================================
# 六、判断英文缩写
# ============================================================

def is_abbreviation(text, position):
    if (
        position > 0
        and position + 1 < len(text)
        and text[position - 1].isdigit()
        and text[position + 1].isdigit()
    ):
        return True

    match = re.search(r"([A-Za-z](?:[A-Za-z.]*)?)$", text[:position])
    if not match:
        return False

    token = match.group(1).lower()
    flat = token.replace(".", "")

    if flat in TITLE_ABBREVIATIONS:
        return True
    if len(flat) == 1 and flat.isalpha() and flat not in {"i", "a"}:
        return True
    if token in OTHER_ABBREVIATIONS:
        return True
    if re.fullmatch(r"[a-z](?:\.[a-z])+", token):
        return True

    return False


# ============================================================
# 七、句子识别（中 / 英 / 日文混合）
# ============================================================

def split_block_sentences(block):
    """把一段文本按句末标点切成句子（保留段内换行）。"""
    sentences = []
    start = 0
    n = len(block)
    i = 0

    while i < n:
        ch = block[i]
        if ch not in SENTENCE_ENDERS:
            i += 1
            continue

        is_dot = (ch == ".")

        if is_dot and is_abbreviation(block, i):
            i += 1
            continue

        end = i + 1
        while end < n and block[end] in SENTENCE_ENDERS:
            end += 1
        while end < n and block[end] in CLOSING_CHARACTERS:
            end += 1

        next_pos = end
        while next_pos < n and block[next_pos].isspace():
            next_pos += 1

        check_pos = next_pos
        while check_pos < n and block[check_pos] in OPENING_CHARACTERS:
            check_pos += 1

        if is_dot:
            should_split = check_pos < n and (
                block[check_pos].isupper() or is_cjk(block[check_pos])
            )
        else:
            should_split = True

        if should_split:
            sentence = block[start:end].strip()
            if sentence:
                sentences.append(sentence)
            start = next_pos

        i = end

    remaining = block[start:].strip()
    if remaining:
        sentences.append(remaining)

    return sentences


def split_sentences(text, keep_newlines):
    """
    识别句子：
    1. 按空行把文本分成"块"。
    2. 块内：keep_newlines=False 时合并换行；True 时保留换行。
    3. 按句末标点切分；块内无标点则整块作为一句。
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    sentences = []

    for para in re.split(r"\n\s*\n", text):
        if keep_newlines:
            para = para.strip()
        else:
            para = re.sub(r"\s+", " ", para).strip()
        if not para:
            continue
        sentences.extend(split_block_sentences(para))

    return sentences


# ============================================================
# 八、词数统计（中英日混排）
# ============================================================

def count_words(text):
    total = 0
    for token in text.split():
        if any(is_cjk(ch) for ch in token):
            total += sum(1 for ch in token if is_cjk(ch))
            total += len(re.findall(r"[A-Za-z0-9]+", token))
        else:
            total += 1
    return total


# ============================================================
# 九、凸包（斜率优化）工具
# ============================================================

class ConvexHull:
    def __init__(self):
        self.lines = []
        self.head = 0

    def add(self, m, b, index):
        new = (m, b, index)

        while len(self.lines) > self.head and self.lines[-1][0] == m:
            if self.lines[-1][1] <= b:
                return
            self.lines.pop()

        while len(self.lines) - self.head >= 2:
            m1, b1, _ = self.lines[-2]
            m2, b2, _ = self.lines[-1]
            m3, b3, _ = new
            if (b2 - b1) * (m2 - m3) >= (b3 - b2) * (m1 - m2):
                self.lines.pop()
            else:
                break

        self.lines.append(new)

    def query(self, x):
        if self.head >= len(self.lines):
            raise RuntimeError("凸包查询失败。")

        while self.head + 1 < len(self.lines):
            m1, b1, _ = self.lines[self.head]
            m2, b2, _ = self.lines[self.head + 1]
            if m2 * x + b2 <= m1 * x + b1:
                self.head += 1
            else:
                break

        m, b, index = self.lines[self.head]
        return m * x + b, index


# ============================================================
# 十、按目标词数分段（自动决定段数，全局最优）
# ============================================================

def segment_sentences(sentences, target_words, join_sep=" "):
    n = len(sentences)
    if n == 0:
        return []
    if target_words <= 0:
        raise ValueError("目标词数必须大于 0。")

    counts = [count_words(s) for s in sentences]
    prefix = [0]
    for c in counts:
        prefix.append(prefix[-1] + c)

    hull = ConvexHull()
    dp = [None] * (n + 1)
    parent = [-1] * (n + 1)
    dp[0] = 0

    b0 = prefix[0] + target_words
    hull.add(-2 * b0, b0 * b0, 0)

    for j in range(1, n + 1):
        x = prefix[j]
        best_val, best_i = hull.query(x)
        dp[j] = x * x + best_val
        parent[j] = best_i

        b = prefix[j] + target_words
        hull.add(-2 * b, dp[j] + b * b, j)

    boundaries = []
    j = n
    while j > 0:
        i = parent[j]
        if i < 0 or i >= j:
            raise RuntimeError("分段路径恢复失败。")
        boundaries.append((i, j))
        j = i

    boundaries.reverse()
    return [join_sep.join(sentences[s:e]) for s, e in boundaries]


# ============================================================
# 十一、把段落均分为指定数量的 Part
# ============================================================

def split_into_parts(blocks, num_parts):
    n = len(blocks)
    if n == 0:
        return []
    k = max(1, min(int(num_parts), n))
    if k == 1:
        return [blocks]

    counts = [count_words(b) for b in blocks]
    prefix = [0]
    for c in counts:
        prefix.append(prefix[-1] + c)
    total = prefix[-1]

    prev = [None] * (n + 1)
    prev[0] = 0
    parents = [[-1] * (n + 1) for _ in range(k + 1)]

    for g in range(1, k + 1):
        cur = [None] * (n + 1)
        hull = ConvexHull()

        for j in range(g, n + 1):
            i = j - 1
            if prev[i] is not None:
                b = k * prefix[i] + total
                hull.add(-2 * b, prev[i] + b * b, i)

            x = k * prefix[j]
            best_val, best_i = hull.query(x)
            cur[j] = x * x + best_val
            parents[g][j] = best_i

        prev = cur

    boundaries = []
    j = n
    for g in range(k, 0, -1):
        i = parents[g][j]
        if i < 0:
            raise RuntimeError("分段路径恢复失败。")
        boundaries.append((i, j))
        j = i

    boundaries.reverse()
    return [blocks[s:e] for s, e in boundaries]


# ============================================================
# 十二、自动分 Part（每20段一组）
# ============================================================

def group_parts(blocks):
    total = len(blocks)
    if total == 0:
        return []
    if total <= PARAGRAPHS_PER_GROUP:
        return [blocks]

    full_groups, remainder = divmod(total, PARAGRAPHS_PER_GROUP)

    if remainder >= MIN_LAST_GROUP_SIZE:
        sizes = [PARAGRAPHS_PER_GROUP] * full_groups + [remainder]
    else:
        group_count = full_groups
        base_size, extra = divmod(total, group_count)
        sizes = [
            base_size + (1 if i < extra else 0)
            for i in range(group_count)
        ]

    groups = []
    start = 0
    for size in sizes:
        groups.append(blocks[start:start + size])
        start += size
    return groups


# ============================================================
# 十三、格式化输出
# ============================================================

def build_output(blocks, number_flag, parts_flag, num_parts):
    if parts_flag:
        groups = (
            split_into_parts(blocks, num_parts)
            if num_parts > 0 else group_parts(blocks)
        )
    else:
        groups = [blocks]

    sections = []
    idx = 1

    for g_no, group in enumerate(groups, 1):
        if number_flag:
            body = "\n".join(f"{idx + k}. {b}" for k, b in enumerate(group))
            idx += len(group)
        else:
            body = "\n\n".join(group)

        if parts_flag:
            sections.append(f"Part {g_no}\n\n{body}")
        else:
            sections.append(body)

    if parts_flag:
        return "\n\n".join(sections).rstrip() + "\n"
    return "\n\n".join(sections).strip() + "\n"


# ============================================================
# 十四、生成不覆盖已有文件的路径
# ============================================================

def get_unique_path(path):
    path = Path(path)
    if not path.exists():
        return path

    counter = 2
    while True:
        new_path = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        if not new_path.exists():
            return new_path
        counter += 1


# ============================================================
# 十五、核心流水线（文件与粘贴内容共用）
# ============================================================

def run_pipeline(text, options):
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    strip_time = bool(options.get("strip_time", True))
    keep_newlines = bool(options.get("keep_newlines", False))
    segment_flag = bool(options.get("segment", True))
    number_flag = bool(options.get("number", True)) and segment_flag
    parts_flag = bool(options.get("parts", True)) and segment_flag
    target_words = max(1, int(options.get("target_words", 100)))
    num_parts = max(0, int(options.get("num_parts", 0)))

    if strip_time:
        text = strip_timestamps(text)
    if not keep_newlines:
        text = merge_lines(text)

    if not text.strip():
        raise ValueError("没有可处理的有效文本内容。")

    total_words = count_words(text)

    if segment_flag:
        sentences = split_sentences(text, keep_newlines)
        if not sentences:
            raise ValueError("没有识别到有效句子。")
        join_sep = "\n" if keep_newlines else " "
        blocks = segment_sentences(sentences, target_words, join_sep)
        sentence_count = len(sentences)
    else:
        blocks = [text.strip()]
        sentence_count = 0

    output_text = build_output(blocks, number_flag, parts_flag, num_parts)

    paragraph_word_counts = [count_words(b) for b in blocks]

    if parts_flag:
        groups = (
            split_into_parts(blocks, num_parts)
            if num_parts > 0 else group_parts(blocks)
        )
        parts_count = len(groups)
        group_sizes = [len(g) for g in groups]
    else:
        parts_count = 0
        group_sizes = []

    info = {
        "words": total_words,
        "sentences": sentence_count,
        "paragraphs": len(blocks),
        "parts_count": parts_count,
        "paragraph_word_counts": paragraph_word_counts,
        "group_sizes": group_sizes,
    }
    return output_text, info


# ============================================================
# 十六、处理单个文件
# ============================================================

def process_file(file_path, options):
    file_path = Path(file_path)
    text = read_text_file(file_path)
    output_text, info = run_pipeline(text, options)

    output_dir = file_path.parent / "Processed"
    output_dir.mkdir(parents=True, exist_ok=True)

    output_path = get_unique_path(output_dir / f"{file_path.stem}.txt")
    output_path.write_text(output_text, encoding="utf-8")

    segment_flag = bool(options.get("segment", True))
    parts_flag = bool(options.get("parts", True)) and segment_flag
    target_words = max(1, int(options.get("target_words", 100)))

    report = []
    report.append("=" * 60)
    report.append(f"输入文件：{file_path}")
    report.append(f"输出文件：{output_path}")
    report.append(f"总字数/词数：{info['words']}")
    if segment_flag:
        report.append(f"识别句子数：{info['sentences']}")
        report.append(f"每段目标字/词数：{target_words}")
        report.append(f"段落数：{info['paragraphs']}")
        report.append(f"各段字/词数：{info['paragraph_word_counts']}")
    else:
        report.append("分段：否")
    if parts_flag:
        report.append(f"Part 数量：{info['parts_count']}")
        report.append(f"各 Part 段数：{info['group_sizes']}")
    report.append("=" * 60)

    report_text = "\n".join(report)
    print(report_text)

    report_path = output_dir / "处理报告.txt"
    with report_path.open("a", encoding="utf-8") as f:
        f.write(report_text)
        f.write("\n\n")

    return {
        "input": str(file_path),
        "output": str(output_path),
        "words": info["words"],
        "sentences": info["sentences"],
        "paragraphs": info["paragraphs"],
        "parts_count": info["parts_count"],
    }


# ============================================================
# 十七、批量处理
# ============================================================

def batch_process(file_paths, options):
    success_count = 0
    failure_count = 0
    results = []

    for fp in file_paths:
        try:
            r = process_file(fp, options)
            results.append(r)
            success_count += 1
        except Exception as e:
            failure_count += 1
            print(f"\n处理失败：{fp}\n错误原因：{e}\n")
            results.append({"input": str(fp), "error": str(e)})

    return success_count, failure_count, results


# ============================================================
# 十八、选项保存 / 读取
# ============================================================

def load_options():
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        opt = dict(DEFAULT_OPTIONS)
        for key in DEFAULT_OPTIONS:
            if key in data:
                opt[key] = data[key]
        opt["target_words"] = int(opt["target_words"])
        opt["num_parts"] = int(opt["num_parts"])
        return opt
    except Exception:
        return dict(DEFAULT_OPTIONS)


def save_options(opt):
    try:
        CONFIG_PATH.write_text(
            json.dumps(opt, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


# ============================================================
# 十九、结果摘要
# ============================================================

def make_summary(total, success_count, failure_count, results):
    lines = ["批量处理完成！", ""]
    lines.append(f"选择文件数：{total}")
    lines.append(f"成功处理：{success_count}")
    lines.append(f"处理失败：{failure_count}")
    lines.append("")

    for r in results:
        name = Path(r["input"]).name
        if "error" in r:
            lines.append(f"失败：{name}（{r['error']}）")
        else:
            lines.append(
                f"成功：{name} —— 字数/词数 {r['words']}，"
                f"句子 {r['sentences']}，段数 {r['paragraphs']}，"
                f"Part {r['parts_count']}"
            )

    return "\n".join(lines)


def show_summary(parent, summary_text, failure_count):
    print(summary_text)
    if failure_count == 0:
        messagebox.showinfo("处理完成", summary_text, parent=parent)
    else:
        messagebox.showwarning("处理完成（部分文件失败）", summary_text, parent=parent)


# ============================================================
# 二十、结果窗口（复制 / 保存）
# ============================================================

class ResultWindow:
    def __init__(self, parent, result_text, info):
        self.top = tk.Toplevel(parent)
        self.top.title("转换结果")
        self.top.geometry("640x520")
        self.result_text = result_text

        info_text = (
            f"字数/词数：{info['words']} ｜ 句子：{info['sentences']} ｜ "
            f"段落：{info['paragraphs']} ｜ Part：{info['parts_count']}"
        )
        tk.Label(self.top, text=info_text, anchor="w").pack(
            fill="x", padx=10, pady=(8, 4)
        )

        frame = tk.Frame(self.top)
        frame.pack(fill="both", expand=True, padx=10, pady=4)
        scroll = tk.Scrollbar(frame)
        scroll.pack(side="right", fill="y")
        self.txt = tk.Text(frame, wrap="word", yscrollcommand=scroll.set)
        self.txt.pack(side="left", fill="both", expand=True)
        scroll.config(command=self.txt.yview)
        self.txt.insert("1.0", result_text)

        btns = tk.Frame(self.top)
        btns.pack(pady=10)
        tk.Button(btns, text="复制全部", command=self.copy_all, width=12).pack(
            side="left", padx=6
        )
        tk.Button(btns, text="保存为 TXT", command=self.save_txt, width=12).pack(
            side="left", padx=6
        )
        tk.Button(btns, text="关闭", command=self.top.destroy, width=10).pack(
            side="left", padx=6
        )

    def copy_all(self):
        self.top.clipboard_clear()
        self.top.clipboard_append(self.result_text)
        self.top.update()
        messagebox.showinfo("已复制", "结果已复制到剪贴板。", parent=self.top)

    def save_txt(self):
        path = filedialog.asksaveasfilename(
            title="保存为 TXT",
            defaultextension=".txt",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
            parent=self.top,
        )
        if not path:
            return
        Path(path).write_text(self.result_text, encoding="utf-8")
        messagebox.showinfo("已保存", f"已保存到：\n{path}", parent=self.top)


# ============================================================
# 二十一、选项窗口
# ============================================================

class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("文本 / 字幕处理工具")
        self.root.resizable(False, False)

        self.var_strip = tk.BooleanVar()
        self.var_keep = tk.BooleanVar()   # True=保留换行, False=不保留换行
        self.var_segment = tk.BooleanVar()
        self.var_number = tk.BooleanVar()
        self.var_parts = tk.BooleanVar()
        self.var_target = tk.IntVar()
        self.var_num_parts = tk.IntVar()

        self._build_widgets()
        self._load_into_gui()
        self.refresh_states()

    def _build_widgets(self):
        frm = tk.Frame(self.root)
        frm.pack(padx=14, pady=12, fill="both")

        tk.Label(
            frm, text="处理步骤（勾选要执行的操作）", font=("", 10, "bold")
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))

        # 去除时间轴
        self.chk_strip = tk.Checkbutton(
            frm, text="去除时间轴",
            variable=self.var_strip, command=self.refresh_states,
        )
        self.chk_strip.grid(row=1, column=0, columnspan=3, sticky="w", pady=3)

        # 换行子选项（缩进）
        keep_frame = tk.Frame(frm)
        keep_frame.grid(row=2, column=0, columnspan=3, sticky="w", padx=(28, 0), pady=2)
        tk.Radiobutton(
            keep_frame, text="保留换行", variable=self.var_keep, value=True,
        ).pack(side="left")
        tk.Radiobutton(
            keep_frame, text="不保留换行", variable=self.var_keep, value=False,
        ).pack(side="left", padx=(12, 0))

        # 按词数分段 + 目标字/词数 + 快捷选项
        self.chk_segment = tk.Checkbutton(
            frm, text="按词数分段",
            variable=self.var_segment, command=self.refresh_states,
        )
        self.chk_segment.grid(row=3, column=0, sticky="w", pady=3)
        tk.Label(frm, text="每段目标字/词数：").grid(row=3, column=1, sticky="e")
        self.spin_target = tk.Spinbox(
            frm, from_=1, to=100000, textvariable=self.var_target, width=8,
        )
        self.spin_target.grid(row=3, column=2, sticky="w", padx=(4, 0))

        quick_frame = tk.Frame(frm)
        quick_frame.grid(row=4, column=0, columnspan=3, sticky="w", pady=2)
        tk.Label(quick_frame, text="快捷：").pack(side="left")
        self.btn_en = tk.Button(
            quick_frame, text="英文 100", width=8,
            command=lambda: self.var_target.set(100),
        )
        self.btn_en.pack(side="left", padx=(4, 0))
        self.btn_ja = tk.Button(
            quick_frame, text="日文 220", width=8,
            command=lambda: self.var_target.set(220),
        )
        self.btn_ja.pack(side="left", padx=(4, 0))
        self.btn_zh = tk.Button(
            quick_frame, text="中文 160", width=8,
            command=lambda: self.var_target.set(160),
        )
        self.btn_zh.pack(side="left", padx=(4, 0))

        self.chk_number = tk.Checkbutton(
            frm, text="段落前添加序号",
            variable=self.var_number, command=self.refresh_states,
        )
        self.chk_number.grid(row=5, column=0, columnspan=3, sticky="w", pady=3)

        self.chk_parts = tk.Checkbutton(
            frm, text="分成 Part",
            variable=self.var_parts, command=self.refresh_states,
        )
        self.chk_parts.grid(row=6, column=0, sticky="w", pady=3)
        tk.Label(frm, text="Part 数量（0=自动）：").grid(row=6, column=1, sticky="e")
        self.spin_parts = tk.Spinbox(
            frm, from_=0, to=10000, textvariable=self.var_num_parts, width=8,
        )
        self.spin_parts.grid(row=6, column=2, sticky="w", padx=(4, 0))

        tk.Label(
            frm,
            text="提示：\n"
                 "· 去除时间轴：勾选＝删除序号/时间轴；不勾选＝按纯文本处理。\n"
                 "· 保留换行：输出保留原有换行；不保留换行＝合并为一行。\n"
                 "· 分段：若文本没有明确句末标点，会把一块字幕（或一段）\n"
                 "  当作一句话；支持中/英/日文混合。\n"
                 "· 序号与 Part 仅在分段时生效。",
            fg="#666666", justify="left",
        ).grid(row=7, column=0, columnspan=3, sticky="w", pady=(8, 2))

        btn = tk.Frame(frm)
        btn.grid(row=8, column=0, columnspan=3, pady=(6, 0))
        tk.Button(
            btn, text="选择文件并处理", command=self.choose_and_process, width=16,
        ).pack(side="left", padx=6)
        tk.Button(
            btn, text="退出", command=self.root.destroy, width=10,
        ).pack(side="left", padx=6)

        # ---- 粘贴区 ----
        tk.Label(
            frm, text="粘贴内容（直接粘贴文本，点下方按钮转换）：",
        ).grid(row=9, column=0, columnspan=3, sticky="w", pady=(14, 2))

        paste_frame = tk.Frame(frm)
        paste_frame.grid(row=10, column=0, columnspan=3, sticky="nsew")
        paste_scroll = tk.Scrollbar(paste_frame)
        paste_scroll.pack(side="right", fill="y")
        self.txt_paste = tk.Text(
            paste_frame, height=8, width=64, wrap="word",
            yscrollcommand=paste_scroll.set,
        )
        self.txt_paste.pack(side="left", fill="both", expand=True)
        paste_scroll.config(command=self.txt_paste.yview)

        paste_btns = tk.Frame(frm)
        paste_btns.grid(row=11, column=0, columnspan=3, pady=(6, 0))
        tk.Button(
            paste_btns, text="转换粘贴内容", command=self.convert_paste, width=16,
        ).pack(side="left", padx=6)
        tk.Button(
            paste_btns, text="清空", command=self.clear_paste, width=10,
        ).pack(side="left", padx=6)

    def refresh_states(self):
        seg = self.var_segment.get()
        seg_state = tk.NORMAL if seg else tk.DISABLED

        self.spin_target.config(state=seg_state)
        self.btn_en.config(state=seg_state)
        self.btn_ja.config(state=seg_state)
        self.btn_zh.config(state=seg_state)
        self.chk_number.config(state=seg_state)
        self.chk_parts.config(state=seg_state)

        parts_state = (
            tk.NORMAL if (seg and self.var_parts.get()) else tk.DISABLED
        )
        self.spin_parts.config(state=parts_state)

    def _load_into_gui(self):
        opt = load_options()
        self.var_strip.set(bool(opt["strip_time"]))
        self.var_keep.set(bool(opt["keep_newlines"]))
        self.var_segment.set(bool(opt["segment"]))
        self.var_number.set(bool(opt["number"]))
        self.var_parts.set(bool(opt["parts"]))
        self.var_target.set(int(opt["target_words"]))
        self.var_num_parts.set(int(opt["num_parts"]))

    def _collect_options(self):
        def safe_int(var, default):
            try:
                return int(var.get())
            except (tk.TclError, ValueError):
                return default

        return {
            "strip_time": bool(self.var_strip.get()),
            "keep_newlines": bool(self.var_keep.get()),
            "segment": bool(self.var_segment.get()),
            "number": bool(self.var_number.get()),
            "parts": bool(self.var_parts.get()),
            "target_words": safe_int(self.var_target, DEFAULT_OPTIONS["target_words"]),
            "num_parts": safe_int(self.var_num_parts, 0),
        }

    def choose_and_process(self):
        opt = self._collect_options()
        save_options(opt)

        file_paths = filedialog.askopenfilenames(
            title="选择要处理的文件（SRT / VTT / TXT）",
            filetypes=[
                ("字幕/文本文件", "*.srt *.vtt *.txt"),
                ("所有文件", "*.*"),
            ],
        )
        if not file_paths:
            return

        success_count, failure_count, results = batch_process(file_paths, opt)
        summary = make_summary(
            len(file_paths), success_count, failure_count, results
        )
        show_summary(self.root, summary, failure_count)

    def clear_paste(self):
        self.txt_paste.delete("1.0", "end")

    def convert_paste(self):
        text = self.txt_paste.get("1.0", "end").strip()
        if not text:
            messagebox.showwarning("提示", "请先粘贴要转换的内容。", parent=self.root)
            return

        opt = self._collect_options()
        save_options(opt)

        try:
            output_text, info = run_pipeline(text, opt)
        except Exception as e:
            messagebox.showerror("转换失败", str(e), parent=self.root)
            return

        ResultWindow(self.root, output_text, info)


# ============================================================
# 二十二、程序入口
# ============================================================

def main():
    args = sys.argv[1:]

    if args:
        opt = load_options()
        file_paths = [Path(a) for a in args]
        success_count, failure_count, results = batch_process(file_paths, opt)
        summary = make_summary(
            len(file_paths), success_count, failure_count, results
        )

        root = tk.Tk()
        root.withdraw()
        show_summary(root, summary, failure_count)
        root.destroy()
    else:
        app = App()
        app.root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        import traceback
        tb = traceback.format_exc()
        print(tb)
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("程序出错", tb)
            root.destroy()
        except Exception:
            pass
        try:
            input("按回车键退出...")
        except Exception:
            pass
