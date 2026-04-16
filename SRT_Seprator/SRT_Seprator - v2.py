import tkinter as tk
from tkinter import filedialog, messagebox
import re
import os

# ==========================================
# 核心处理逻辑 (复用之前的代码)
# ==========================================

def time_to_ms(time_str):
    """将 SRT 时间格式转换为毫秒"""
    h, m, s_ms = time_str.split(':')
    s, ms = s_ms.split(',')
    return int(h) * 3600000 + int(m) * 60000 + int(s) * 1000 + int(ms)

def ms_to_time(ms):
    """将毫秒转换为 SRT 时间格式"""
    h = ms // 3600000
    m = (ms % 3600000) // 60000
    s = (ms % 60000) // 1000
    ms = ms % 1000
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def strip_tags(text):
    """去除简单 HTML 标签，仅用于长度和权重计算。"""
    return re.sub(r"<[^>]+>", "", text)

def split_plain_text(text):
    """拆分纯文本：优先空格，其次中英文标点。"""
    parts = [p.strip() for p in text.split(" ") if p.strip()]
    if len(parts) > 1:
        return parts
    parts = [p.strip() for p in re.split(r"(?<=[，。！？；、,.!?])", text) if p.strip()]
    return parts

def split_text_keep_font_wrapper(text):
    """若整句被 <font...>...</font> 包裹，只拆正文并保持标签完整。"""
    font_match = re.fullmatch(r"\s*(<font\b[^>]*>)(.*?)(</font>)\s*", text, flags=re.IGNORECASE | re.DOTALL)
    if not font_match:
        return split_plain_text(text)

    open_tag, inner_text, close_tag = font_match.groups()
    inner_parts = split_plain_text(inner_text)
    if len(inner_parts) <= 1:
        return [text]
    return [f"{open_tag}{part}{close_tag}" for part in inner_parts]

def process_subtitle_line(start_time_str, end_time_str, text, max_length):
    """处理单行字幕"""
    # 1. 判断长度
    visible_text = strip_tags(text).strip()
    if len(visible_text) <= max_length:
        return [{'start': start_time_str, 'end': end_time_str, 'text': text}]
    
    # 2. 尝试拆分（优先保持 font 标签结构）
    parts = split_text_keep_font_wrapper(text)
    
    if len(parts) <= 1:
        return [{'start': start_time_str, 'end': end_time_str, 'text': text}]

    # 3. 计算时间分配
    start_ms = time_to_ms(start_time_str)
    end_ms = time_to_ms(end_time_str)
    total_duration = end_ms - start_ms
    part_weights = [max(1, len(strip_tags(p).strip())) for p in parts]
    total_char_count = sum(part_weights)
    
    new_subtitles = []
    current_start_ms = start_ms
    
    for i, part in enumerate(parts):
        part_duration = int((part_weights[i] / total_char_count) * total_duration)
        current_end_ms = current_start_ms + part_duration
        
        # 修正最后一段的时间
        if i == len(parts) - 1:
            current_end_ms = end_ms
            
        new_subtitles.append({
            'start': ms_to_time(current_start_ms),
            'end': ms_to_time(current_end_ms),
            'text': part
        })
        current_start_ms = current_end_ms
        
    return new_subtitles

def enforce_min_gap(subtitles, min_gap_ms=100, min_duration_ms=50):
    """确保相邻字幕至少留出最小间隔。"""
    if len(subtitles) < 2:
        return subtitles

    for i in range(len(subtitles) - 1):
        current_item = subtitles[i]
        next_item = subtitles[i + 1]

        current_start = time_to_ms(current_item['start'])
        current_end = time_to_ms(current_item['end'])
        next_start = time_to_ms(next_item['start'])
        next_end = time_to_ms(next_item['end'])

        current_duration = current_end - current_start
        next_duration = next_end - next_start
        current_gap = next_start - current_end

        if current_gap >= min_gap_ms:
            continue

        need_adjust = min_gap_ms - current_gap

        current_available = max(0, current_duration - min_duration_ms)
        next_available = max(0, next_duration - min_duration_ms)

        # 优先对半分配调整量，不够再由另一侧补足。
        shrink_current = min(current_available, need_adjust // 2)
        shrink_next = min(next_available, need_adjust - shrink_current)

        remaining = need_adjust - (shrink_current + shrink_next)
        if remaining > 0:
            extra_current = min(current_available - shrink_current, remaining)
            shrink_current += extra_current
            remaining -= extra_current

        if remaining > 0:
            extra_next = min(next_available - shrink_next, remaining)
            shrink_next += extra_next

        current_end -= shrink_current
        next_start += shrink_next

        current_item['end'] = ms_to_time(current_end)
        next_item['start'] = ms_to_time(next_start)

    return subtitles

def core_logic(input_path, max_length):
    """文件处理主入口"""
    if max_length <= 0:
        raise ValueError("最大字符长度必须大于 0")

    filename, ext = os.path.splitext(input_path)
    output_path = f"{filename}_processed{ext}"

    with open(input_path, 'r', encoding='utf-8-sig') as f:
        content = f.read()
    
    srt_blocks = re.split(r"\n\s*\n", content.strip())
    processed_blocks = []
    new_index = 1
    subtitle_items = []
    
    for block in srt_blocks:
        lines = [line.strip() for line in block.strip().splitlines() if line.strip()]
        if len(lines) < 3:
            continue
            
        time_line = lines[1]
        text_body = " ".join(lines[2:]).strip()
        
        time_match = re.fullmatch(r"(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})", time_line)
        if not time_match:
            continue
            
        start_str, end_str = time_match.groups()
        results = process_subtitle_line(start_str, end_str, text_body, max_length)

        subtitle_items.extend(results)

    subtitle_items = enforce_min_gap(subtitle_items, min_gap_ms=100, min_duration_ms=50)

    for item in subtitle_items:
        new_block = f"{new_index}\n{item['start']} --> {item['end']}\n{item['text']}\n"
        processed_blocks.append(new_block)
        new_index += 1

    with open(output_path, 'w', encoding='utf-8') as f:
        f.write("\n".join(processed_blocks))
        
    return output_path

# ==========================================
# GUI 界面逻辑
# ==========================================

class App:
    def __init__(self, root):
        self.root = root
        self.root.title("战地6字幕智能拆分工具 - By AI助手")
        self.root.geometry("500x250")
        self.root.resizable(False, False)

        # 1. 标题
        title_label = tk.Label(root, text="SRT 字幕长难句自动拆分", font=("微软雅黑", 14, "bold"))
        title_label.pack(pady=15)

        # 2. 文件选择区域
        file_frame = tk.Frame(root)
        file_frame.pack(pady=5, padx=20, fill="x")
        
        self.file_path_var = tk.StringVar()
        entry_file = tk.Entry(file_frame, textvariable=self.file_path_var, width=40)
        entry_file.pack(side="left", padx=5)
        
        btn_select = tk.Button(file_frame, text="选择SRT文件", command=self.select_file)
        btn_select.pack(side="left")

        # 3. 参数设置区域
        param_frame = tk.Frame(root)
        param_frame.pack(pady=10)
        
        tk.Label(param_frame, text="最大字符长度限制:").pack(side="left")
        self.length_var = tk.StringVar(value="16") # 默认值 16
        entry_len = tk.Entry(param_frame, textvariable=self.length_var, width=5)
        entry_len.pack(side="left", padx=5)
        tk.Label(param_frame, text="字").pack(side="left")

        # 4. 运行按钮
        self.btn_run = tk.Button(root, text="开始处理", font=("微软雅黑", 12), bg="#4CAF50", fg="white", command=self.run_process)
        self.btn_run.pack(pady=15, ipadx=20, ipady=5)
        
        # 5. 状态栏
        self.status_label = tk.Label(root, text="准备就绪", fg="gray")
        self.status_label.pack(side="bottom", pady=5)

    def select_file(self):
        file_path = filedialog.askopenfilename(filetypes=[("SRT Subtitles", "*.srt")])
        if file_path:
            self.file_path_var.set(file_path)
            self.status_label.config(text="已选择文件，等待处理...", fg="black")

    def run_process(self):
        input_path = self.file_path_var.get()
        if not input_path:
            messagebox.showwarning("提示", "请先选择一个SRT字幕文件！")
            return
        
        if not os.path.exists(input_path):
            messagebox.showerror("错误", "文件不存在！")
            return

        try:
            max_len = int(self.length_var.get())
        except ValueError:
            messagebox.showerror("错误", "字符长度必须是整数！")
            return

        self.btn_run.config(state="disabled", text="处理中...")
        self.root.update()

        try:
            output_file = core_logic(input_path, max_len)
            self.status_label.config(text=f"处理成功！", fg="green")
            messagebox.showinfo("成功", f"搞定！\n新文件已生成：\n{output_file}")
        except Exception as e:
            messagebox.showerror("处理失败", f"报错信息：{str(e)}")
            self.status_label.config(text="处理失败", fg="red")
        finally:
            self.btn_run.config(state="normal", text="开始处理")

if __name__ == "__main__":
    root = tk.Tk()
    app = App(root)
    root.mainloop()
