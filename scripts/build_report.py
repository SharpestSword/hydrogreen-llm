#!/usr/bin/env python3
"""生成《智能体设计报告》DOCX：文字、表格、架构图与截图。

运行（使用带 python-docx / Pillow 的运行时）：
    python scripts/build_report.py
输出：
    docs/智能体设计报告.docx
    docs/images/fig-architecture.png
    docs/images/fig-pipeline.png
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
IMAGES = ROOT / "docs" / "images"
OUT = ROOT / "docs" / "智能体设计报告.docx"

GREEN = "14532D"
GREEN_LIGHT = "E8F5EE"
GRAY = "595959"

FONT_SANS = "C:/Windows/Fonts/msyh.ttc"
FONT_SANS_BOLD = "C:/Windows/Fonts/msyhbd.ttc"

# --------------------------------------------------------------------------- 图


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_SANS_BOLD if bold else FONT_SANS, size)


def _center(draw: ImageDraw.ImageDraw, box, text: str, font, fill="#0F2E22") -> None:
    x0, y0, x1, y1 = box
    draw.multiline_text(
        ((x0 + x1) / 2, (y0 + y1) / 2),
        text,
        font=font,
        fill=fill,
        anchor="mm",
        align="center",
        spacing=8,
    )


def _box(draw, box, title, sub="", fill="#F2FAF6", border="#2E7D5B") -> None:
    draw.rounded_rectangle(box, radius=18, fill=fill, outline=border, width=3)
    x0, y0, x1, y1 = box
    if sub:
        _center(draw, (x0, y0, x1, y0 + (y1 - y0) * 0.45), title, _font(30, True))
        _center(draw, (x0, y0 + (y1 - y0) * 0.40, x1, y1), sub, _font(22), fill="#33544A")
    else:
        _center(draw, box, title, _font(28, True))


def _arrow(draw, start, end, fill="#2E7D5B", width=4) -> None:
    draw.line([start, end], fill=fill, width=width)
    (x1, y1), (x2, y2) = start, end
    angle = math.atan2(y2 - y1, x2 - x1)
    size = 16
    left = (x2 - size * math.cos(angle - 0.45), y2 - size * math.sin(angle - 0.45))
    right = (x2 - size * math.cos(angle + 0.45), y2 - size * math.sin(angle + 0.45))
    draw.polygon([end, left, right], fill=fill)


def build_architecture() -> Path:
    """系统分层架构图（5 层）。"""
    W, H = 1500, 950
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)

    layers = [
        ("浏览器前端  web/", "对话界面 · 指标卡 · 减排路径图 · 工具调用轨迹"),
        ("HTTP 服务  server.py", "REST：/api/chat · /api/estimate · /api/health · 静态资源"),
        ("Agent 编排  agent.py", "大模型函数调用循环   |   内置规划器（意图 + 槽位 + 编排）"),
        ("ToolBox  tools.py", "训练测算 · 推理测算 · 模型比选 · 水电中和 · 知识检索"),
        ("计算内核 + 知识库", "engine.py / greenscale.py · kb.py · data/*.json"),
    ]
    top, height, gap = 26, 146, 40
    for i, (title, sub) in enumerate(layers):
        y = top + i * (height + gap)
        _box(d, (40, y, W - 40, y + height), title, sub, fill="#F4FBF7" if i % 2 == 0 else "#EAF6EF")
        if i < len(layers) - 1:
            _arrow(d, (W // 2, y + height + 4), (W // 2, y + height + gap - 6))

    path = IMAGES / "fig-architecture.png"
    img.save(path)
    return path


def build_pipeline() -> Path:
    """计算链路图（纵向六步，保证打印可读）。"""
    steps = [
        ("① 输入", "模型规模 N  ·  训练 token D  ·  卡型 / 工期 / 地区"),
        ("② 计算量", "FLOPs = 6·N·D（MoE 取激活参数）"),
        ("③ GPU 卡时", "FLOPs ÷（峰值算力 × MFU × 3600）"),
        ("④ 设施用电", "卡数 × 功率 × (1+配套) × PUE × 时长"),
        ("⑤ 碳排放", "用电 × (1−绿电比) × 电网因子"),
        ("⑥ 水电中和", "电量 ÷（电网因子 − 水电因子）；满发小时 / 水量"),
    ]
    W, H = 820, 1075
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)

    bw, bh, gap = 720, 136, 36
    x = (W - bw) // 2
    y = 24
    for i, (title, sub) in enumerate(steps):
        _box(d, (x, y, x + bw, y + bh), title, sub, fill="#F4FBF7" if i % 2 == 0 else "#EAF6EF")
        if i < len(steps) - 1:
            _arrow(d, (W // 2, y + bh + 3), (W // 2, y + bh + gap - 3))
        y += bh + gap
    path = IMAGES / "fig-pipeline.png"
    img.save(path)
    return path


# --------------------------------------------------------------------------- docx 基础


def _run_font(run, name="宋体", size=10.5, bold=False, color=None, italic=False) -> None:
    run.font.name = name
    run.font.size = Pt(size)
    run.bold = bold
    run.italic = italic
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def _shade(cell, fill: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcpr.append(shd)


def _repeat_header(row) -> None:
    trpr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    trpr.append(el)


def _bottom_border(p, color=GREEN, size=8) -> None:
    ppr = p._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    borders.append(bottom)
    ppr.append(borders)


class Report:
    def __init__(self) -> None:
        self.doc = Document()
        self._setup_page()
        self._setup_styles()
        self.first_h1 = True

    # -- 页面与样式 -----------------------------------------------------
    def _setup_page(self) -> None:
        sec = self.doc.sections[0]
        sec.page_width = Cm(21)
        sec.page_height = Cm(29.7)
        sec.top_margin = Cm(2.54)
        sec.bottom_margin = Cm(2.4)
        sec.left_margin = Cm(2.7)
        sec.right_margin = Cm(2.4)
        sec.different_first_page_header_footer = True

        header = sec.header.paragraphs[0]
        header.text = ""
        header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r = header.add_run("《绿色算力》课程期末大作业  ·  水智绿算 HydroGreen-LLM")
        _run_font(r, "微软雅黑", 8.5, color="8C8C8C")
        _bottom_border(header, "BFBFBF", 4)

        footer = sec.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = footer.add_run("— ")
        _run_font(r, "宋体", 9, color="8C8C8C")
        self._page_field(footer)
        r2 = footer.add_run(" —")
        _run_font(r2, "宋体", 9, color="8C8C8C")

    @staticmethod
    def _page_field(paragraph) -> None:
        run = paragraph.add_run()
        _run_font(run, "宋体", 9, color="8C8C8C")
        begin = OxmlElement("w:fldChar")
        begin.set(qn("w:fldCharType"), "begin")
        instr = OxmlElement("w:instrText")
        instr.set(qn("xml:space"), "preserve")
        instr.text = " PAGE "
        end = OxmlElement("w:fldChar")
        end.set(qn("w:fldCharType"), "end")
        run._r.append(begin)
        run._r.append(instr)
        run._r.append(end)

    def _setup_styles(self) -> None:
        normal = self.doc.styles["Normal"]
        normal.font.name = "宋体"
        normal.font.size = Pt(10.5)
        normal.element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
        normal.paragraph_format.line_spacing = 1.5
        normal.paragraph_format.space_after = Pt(3)

    # -- 内容元素 -------------------------------------------------------
    def h1(self, text: str) -> None:
        p = self.doc.add_heading(text, level=1)
        p.paragraph_format.page_break_before = True
        self.first_h1 = False
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(10)
        p.paragraph_format.keep_with_next = True
        for r in p.runs:
            _run_font(r, "黑体", 17, bold=True, color=GREEN)
        _bottom_border(p, GREEN, 10)

    def h2(self, text: str) -> None:
        p = self.doc.add_heading(text, level=2)
        p.paragraph_format.space_before = Pt(12)
        p.paragraph_format.space_after = Pt(5)
        p.paragraph_format.keep_with_next = True
        for r in p.runs:
            _run_font(r, "黑体", 13, bold=True, color="1B5E20")

    def h3(self, text: str) -> None:
        p = self.doc.add_heading(text, level=3)
        p.paragraph_format.space_before = Pt(8)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.keep_with_next = True
        for r in p.runs:
            _run_font(r, "黑体", 11, bold=True, color="333333")

    def p(self, text: str, indent: bool = True, size: float = 10.5, align=None, after: float = 3) -> None:
        para = self.doc.add_paragraph()
        pf = para.paragraph_format
        pf.line_spacing = 1.5
        pf.space_after = Pt(after)
        if indent:
            pf.first_line_indent = Pt(size * 2)
        if align is not None:
            para.alignment = align
        for i, part in enumerate(text.split("**")):
            if not part:
                continue
            run = para.add_run(part)
            _run_font(run, "宋体", size, bold=(i % 2 == 1))

    def bullets(self, items: list[str]) -> None:
        for item in items:
            para = self.doc.add_paragraph(style="List Bullet")
            para.paragraph_format.line_spacing = 1.45
            para.paragraph_format.space_after = Pt(2)
            para.paragraph_format.left_indent = Cm(0.74)
            for i, part in enumerate(item.split("**")):
                if part:
                    _run_font(para.add_run(part), "宋体", 10.5, bold=(i % 2 == 1))

    def code(self, text: str) -> None:
        para = self.doc.add_paragraph()
        pf = para.paragraph_format
        pf.left_indent = Cm(0.6)
        pf.line_spacing = 1.1
        pf.space_before = Pt(3)
        pf.space_after = Pt(6)
        pf.keep_together = True
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), "F5F7F6")
        para._p.get_or_add_pPr().append(shd)
        run = para.add_run(text)
        _run_font(run, "Consolas", 9, color="1F3B2E")

    def table(self, headers, rows, widths, size=9.0, align_center=False) -> None:
        t = self.doc.add_table(rows=1, cols=len(headers))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        hdr = t.rows[0]
        _repeat_header(hdr)
        for i, h in enumerate(headers):
            cell = hdr.cells[i]
            cell.width = Cm(widths[i])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _shade(cell, GREEN_LIGHT)
            para = cell.paragraphs[0]
            para.alignment = WD_ALIGN_PARAGRAPH.CENTER
            para.paragraph_format.space_after = Pt(1)
            _run_font(para.add_run(h), "微软雅黑", size, bold=True, color="0F3D2E")

        for row in rows:
            cells = t.add_row().cells
            for i, val in enumerate(row):
                cells[i].width = Cm(widths[i])
                para = cells[i].paragraphs[0]
                para.paragraph_format.space_after = Pt(1)
                para.paragraph_format.line_spacing = 1.15
                if align_center:
                    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for j, part in enumerate(str(val).split("**")):
                    if part:
                        _run_font(para.add_run(part), "宋体", size - 0.5, bold=(j % 2 == 1))

        spacer = self.doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(2)
        spacer.paragraph_format.line_spacing = 1.0

    def figure(self, path: Path, caption: str, width: float = 15.2) -> None:
        para = self.doc.add_paragraph()
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        para.paragraph_format.space_before = Pt(6)
        para.paragraph_format.space_after = Pt(2)
        para.add_run().add_picture(str(path), width=Cm(width))
        cap = self.doc.add_paragraph()
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap.paragraph_format.space_after = Pt(8)
        _run_font(cap.add_run(caption), "宋体", 9, color=GRAY)

    # -- 封面 / 摘要 / 目录 ---------------------------------------------
    def cover(self) -> None:
        for _ in range(3):
            self.doc.add_paragraph()

        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run_font(p.add_run("《绿色算力》课程期末大作业"), "黑体", 14, color="4D7C66")

        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(26)
        _run_font(p.add_run("水利工程大模型算力需求"), "黑体", 26, bold=True, color=GREEN)

        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run_font(p.add_run("与碳中和评估助手"), "黑体", 26, bold=True, color=GREEN)

        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(14)
        _run_font(p.add_run("—— 水智绿算 HydroGreen-LLM 设计与实现"), "楷体", 15, color="33544A")

        line = self.doc.add_paragraph()
        line.alignment = WD_ALIGN_PARAGRAPH.CENTER
        line.paragraph_format.space_before = Pt(18)
        _bottom_border(line, GREEN, 12)

        for _ in range(4):
            self.doc.add_paragraph()

        info = [
            ("课程名称", "绿色算力"),
            ("作品名称", "水智绿算 HydroGreen-LLM"),
            ("组　　别", "第 ____ 组"),
            ("小组成员", "________  ________  ________  ________  ________"),
            ("指导教师", "________________"),
            ("完成日期", "2026 年 12 月"),
        ]
        t = self.doc.add_table(rows=0, cols=2)
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        for key, value in info:
            cells = t.add_row().cells
            cells[0].width = Cm(3.2)
            cells[1].width = Cm(8.8)
            p0 = cells[0].paragraphs[0]
            p0.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            _run_font(p0.add_run(key + "："), "宋体", 11, color="404040")
            p1 = cells[1].paragraphs[0]
            _run_font(p1.add_run(value), "宋体", 11)
            for c in cells:
                tcpr = c._tc.get_or_add_tcPr()
                borders = OxmlElement("w:tcBorders")
                bottom = OxmlElement("w:bottom")
                bottom.set(qn("w:val"), "single")
                bottom.set(qn("w:sz"), "4")
                bottom.set(qn("w:color"), "BFBFBF")
                borders.append(bottom)
                tcpr.append(borders)

    def abstract(self) -> None:
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.page_break_before = True
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(12)
        _run_font(p.add_run("摘　要"), "黑体", 18, bold=True, color=GREEN)
        _bottom_border(p, GREEN, 6)

        self.p(
            "针对水利行业引入大模型时“要多少算力、排多少碳、如何中和”三个决策问题，本文设计并实现了"
            "领域智能体“水智绿算”。系统以 Python 标准库构建零依赖计算内核，把 6ND 算力估算、PUE 能耗折算、"
            "分省电网因子碳排核算与水电站“水头—水量”模型串联为一条可复算链路；通过 5 个工具与 7 篇自建"
            "知识库，让大模型以函数调用方式完成多步测算；在无密钥、断网条件下由内置规划器兜底，保证课堂"
            "与答辩现场可完整演示。",
            indent=True,
        )
        self.p(
            "测试表明：Llama 3.1 70B 训练 15 万亿 token 需约 893 万 H100 卡时、812.8 万 kWh 电与 "
            "4,525.9 tCO₂e；部署四川可降至 2,206.1 t，仅需向家坝满发 1.39 小时、过流 3,718 万 m³；"
            "改用 32B 模型 LoRA 微调，碳排可降至 0.06 t。系统 51 个单元测试全部通过，网页响应 1~4 秒，"
            "单机内存占用约 60 MB。项目说明“绿色”不是一句口号，而是可以被计算、被比较、被优化的工程指标。",
            indent=True,
        )

        p = self.doc.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        _run_font(p.add_run("关键词："), "黑体", 10.5, bold=True)
        _run_font(p.add_run("绿色算力；大模型；碳中和；智能体；工具调用；知识库检索"), "宋体", 10.5)

    def toc(self) -> None:
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.page_break_before = True
        p.paragraph_format.space_before = Pt(6)
        p.paragraph_format.space_after = Pt(14)
        _run_font(p.add_run("目　录"), "黑体", 18, bold=True, color=GREEN)
        _bottom_border(p, GREEN, 6)

        entries = [
            ("1  项目概述", 0),
            ("1.1  智能体名称与定位", 1),
            ("1.2  选题背景", 1),
            ("1.3  应用场景与目标用户", 1),
            ("1.4  主要功能", 1),
            ("1.5  小组分工", 1),
            ("2  课程知识关联", 0),
            ("2.1  绿色算力知识点与系统映射", 1),
            ("2.2  算力—能耗—碳排计算链路", 1),
            ("2.3  水电中和与绿电供给", 1),
            ("2.4  系统自身的绿色设计", 1),
            ("3  系统设计与实现", 0),
            ("3.1  设计原则与技术选型", 1),
            ("3.2  总体架构", 1),
            ("3.3  计算内核", 1),
            ("3.4  知识库检索", 1),
            ("3.5  工具调用", 1),
            ("3.6  智能体编排与兜底策略", 1),
            ("3.7  核心提示词", 1),
            ("3.8  前端界面与接口", 1),
            ("3.9  部署与在线发布", 1),
            ("4  功能测试与优化", 0),
            ("4.1  测试环境与方法", 1),
            ("4.2  测试用例", 1),
            ("4.3  发现的问题与改进", 1),
            ("4.4  测试结果与性能", 1),
            ("5  总结与反思", 0),
            ("5.1  完成情况", 1),
            ("5.2  应用效果", 1),
            ("5.3  不足与改进方向", 1),
            ("5.4  课程学习心得", 1),
            ("附录 A  运行与复现说明", 0),
            ("附录 B  数据来源", 0),
        ]
        for text, level in entries:
            para = self.doc.add_paragraph()
            para.paragraph_format.line_spacing = 1.25
            para.paragraph_format.left_indent = Cm(0.9 if level else 0)
            para.paragraph_format.space_before = Pt(0)
            para.paragraph_format.space_after = Pt(0)
            _run_font(para.add_run(text), "宋体", 10.5, bold=(level == 0), color=GREEN if level == 0 else "262626")


# --------------------------------------------------------------------------- 正文内容


def build() -> Path:
    IMAGES.mkdir(parents=True, exist_ok=True)
    arch = build_architecture()
    pipe = build_pipeline()

    r = Report()
    r.cover()
    r.abstract()
    r.toc()

    # ------------------------------------------------------------------ 1
    r.h1("1  项目概述")
    r.h2("1.1  智能体名称与定位")
    r.p(
        "智能体名称：**水智绿算（HydroGreen-LLM）**，定位为“水利工程大模型算力需求与碳中和评估助手”。"
        "它不是通用聊天机器人，而是自带计算器的领域顾问：用户用自然语言描述“要训练多大的模型、训练多久、"
        "部署在哪”，系统负责把这句话翻译成卡数、卡时、电量、碳排，再折算成“需要哪座水电站满发多久、"
        "耗多少水”。"
    )
    r.p(
        "之所以把“算力”和“碳中和”绑在一起，是因为二者在水利行业是同一个决策的两面：算力决定预算与工期，"
        "碳排放决定项目能否通过绿色审查、是否需要配套绿电。把两者放进同一条计算链路，才能回答“值不值得做、"
        "怎么做更绿”。"
    )

    r.h2("1.2  选题背景")
    r.p(
        "水利行业正在快速数字化：水文预报、大坝安全巡检、水工规程问答、数字孪生调度都开始尝试引入大模型。"
        "但对多数流域机构和设计院来说，真正的拦路虎不是“模型会不会用”，而是三个说不清的问题：要多少张卡？"
        "一年要多少电、排多少碳？如果要做碳中和，需要多少绿电、哪座电站能供？"
    )
    r.p(
        "现有工具要么只算钱（云厂商报价器），要么只算碳（通用碳足迹平台），没有一个能把“模型规模—算力—"
        "能耗—碳排—绿电”串起来，更没有把水电站的水头、装机、年发电量纳入折算。这正是本项目的切入点，"
        "也对应课程“绿色能源与算力协同”“数据中心绿色化”两个方向。"
    )
    r.p(
        "从课程要求看，作业强调“不能只做普通对话界面”，必须体现知识库、工具调用或多步骤工作流。本项目"
        "三者兼备：知识库回答“是什么”，工具调用回答“是多少”，工作流回答“那就换成四川/云南会怎样”。"
    )

    r.h2("1.3  应用场景与目标用户")
    r.table(
        ["场景", "用户的问题", "系统给出的答案"],
        [
            ["项目可研", "院里要建 70B 水利大模型，值不值？", "卡数、工期、电费、碳排、是否需要绿电配套"],
            ["方案比选", "7B、32B、70B 选哪个更合适？", "同口径碳排对比与“够用就好”的选型建议"],
            ["绿电采购", "承诺碳中和，要买多少绿电？", "所需电量、对应水电站满发小时与过流水量"],
            ["教学演示", "绿色算力指标怎么算？", "PUE/CUE/MFU 概念对照 + 可复算的算例"],
        ],
        [3.2, 6.4, 6.2],
    )
    r.p(
        "目标用户包括：水利设计院信息化部门（做可研与预算）、流域管理机构（做绿色低碳规划）、"
        "水电站数字化团队（评估私有化部署）、以及绿色算力相关课程的师生（教学案例）。"
    )

    r.h2("1.4  主要功能")
    r.table(
        ["功能", "说明", "对应课程要求"],
        [
            ["训练算力测算", "6ND 推算 FLOPs、卡时、卡数与工期，支持 12 个模型、8 种加速卡", "工具调用"],
            ["推理能耗测算", "按吞吐推算单 token 能耗、日/年用电与碳排，支持弹性副本", "工具调用"],
            ["碳排核算", "32 个省级电网因子、PUE、绿电占比、制冷方案", "绿色算力知识应用"],
            ["水电中和", "折算所需绿电，落到具体电站满发小时、水量、占年发电量比例", "多步骤工作流"],
            ["模型选型对比", "7B/32B/70B/MoE 同口径对比与绿色建议", "多步骤 + 知识库"],
            ["知识库问答", "7 篇文档、43 个片段、中文 BM25、答案标注出处", "知识库检索"],
            ["多轮追问", "继承上一轮参数，支持“那换成云南呢”", "工作流"],
        ],
        [3.0, 8.6, 4.0],
    )

    r.h2("1.5  小组分工")
    r.table(
        ["成员", "主要工作", "贡献度"],
        [
            ["成员 1（组长）", "选题调研、总体设计、Agent 编排、报告统稿", "30%"],
            ["成员 2", "计算内核、数据整理、单元测试", "20%"],
            ["成员 3", "知识库构建、提示词工程、问答评测", "20%"],
            ["成员 4", "前端界面、部署上线、演示材料", "20%"],
            ["成员 5", "功能测试、案例分析、文档校对", "10%"],
        ],
        [3.6, 9.6, 2.6],
    )
    r.p("（提交前请把成员姓名替换为真实姓名，并按实际贡献调整比例。）", indent=False, size=9, align=WD_ALIGN_PARAGRAPH.CENTER)

    # ------------------------------------------------------------------ 2
    r.h1("2  课程知识关联")
    r.h2("2.1  绿色算力知识点与系统映射")
    r.p(
        "本项目不是把课程概念“贴”在界面上，而是让每一个概念都对应一段可执行的代码或一份可替换的数据。"
        "对应关系如下表所示。"
    )
    r.table(
        ["课程知识点", "在系统中的落点", "实现位置"],
        [
            ["PUE / WUE", "总用电 = IT 用电 × PUE；制冷方案可选液冷/风冷并核算耗水", "engine.py、factors.json"],
            ["CUE", "碳强度 = PUE × 电网因子，按地区差异对比", "engine.py、regions.json"],
            ["MFU", "卡时 = FLOPs ÷（峰值 × MFU × 3600），默认 0.40", "engine.py"],
            ["6ND 估算", "FLOPs = 6 × 激活参数 × token 数，MoE 取激活参数", "engine.py"],
            ["电网排放因子", "32 个省级因子，绿电占比按比例扣减", "regions.json"],
            ["水电生命周期排放", "碳排 ÷（电网因子 − 水电因子）反向求所需电量", "greenscale.py"],
            ["水头与水量", "V = 3.6×10⁶ ÷ (ρ·g·H·η)，落到 12 座电站", "greenscale.py、hydro_stations.json"],
            ["绿电交易 / 绿证", "知识库解释三种绿电形态与核算边界", "knowledge/06"],
            ["东数西算", "按省份因子对比选址减排效果（最多降 75%）", "knowledge/06、agent.py"],
            ["水风光互补", "丰枯矛盾、调节库容、绿电组合建议", "knowledge/01、knowledge/04"],
        ],
        [3.6, 8.2, 4.0],
    )

    r.h2("2.2  算力—能耗—碳排计算链路")
    r.p(
        "整条链路可分为四段：算力、用电、碳排、中和，图 1 把它拆成六个可独立复算的步骤。第一段由模型规模得到"
        "计算量：稠密模型一次前向加反向约需 6 倍参数量乘 token 数，MoE 则按激活参数计算；第二段由计算量得到"
        "卡时与用电，乘单卡功率、节点配套开销与 PUE；第三段由用电得到碳排，乘电网因子并扣减绿电；第四段把"
        "碳排反向折算为绿电电量、水电站满发小时与过流水量。"
    )
    r.figure(pipe, "图 1  算力—能耗—碳排—中和计算链路", width=10.6)
    r.p("核心公式如下：")
    r.code(
        "FLOPs   = 6 × N_active × D\n"
        "GPU 卡时 = FLOPs ÷ (峰值FLOPS × MFU × 3600)\n"
        "卡数     = 卡时 ÷ (训练天数 × 24)\n"
        "IT 电量  = 卡数 × 单卡功率 × (1 + 节点配套) × 运行小时\n"
        "设施用电 = IT 电量 × PUE\n"
        "碳排放   = 设施用电 × (1 − 绿电占比) × 电网因子\n"
        "所需绿电 = 碳排放 ÷ (电网因子 − 水电生命周期因子)\n"
        "过流水量 = 3.6×10⁶ ÷ (ρ·g·H·η)   [m³/kWh]"
    )
    r.p(
        "以 Llama 3.1 70B、15 万亿 token、H100、MFU 0.40 为例：FLOPs ≈ 6.35×10²⁴，单卡有效算力约 198 TFLOPS，"
        "得到约 893 万卡时；按 30 天完成需要 **12,406 张 H100**；按 700W × 80%、节点配套 30%、PUE 1.25 计算，"
        "设施总用电约 **812.8 万 kWh**；在全国平均因子 0.5568 kgCO₂/kWh 下排放 **4,525.9 tCO₂e**。"
    )

    r.h2("2.3  水电中和与绿电供给")
    r.p(
        "水电不是零碳：水库淹没植被腐烂与工程建设都有隐含碳，IPCC 给出的中位数约 24 gCO₂e/kWh。因此严格的中和"
        "应为“所需绿电 = 碳排 ÷（电网因子 − 水电因子）”，忽略这一项会把电量低估约 4.5%。"
    )
    r.p(
        "把电量折算成水量时，高水头电站的优势非常明显：同样发 1 kWh，80 m 水头约需 4.2 m³ 水，202 m 水头只需"
        "约 1.7 m³。这也是系统在推荐电站时同时给出“满发小时”和“过流水量”的原因——在缺水地区，后者的约束"
        "往往更紧。"
    )
    r.p(
        "以四川部署为例：排放 2,206.1 t，需绿电 891.7 万 kWh；向家坝（6,400 MW、100 m 水头）满发 1.39 小时、"
        "过流 3,718 万 m³，仅占其年发电量的 0.29%。若换到云南，排放降到 1,604.5 t，白鹤滩只需满发 0.58 小时。"
        "这些数字直观说明了“选址即减碳”。"
    )

    r.h2("2.4  系统自身的绿色设计")
    r.p(
        "评估绿色算力的系统，自己也不应该是一个“电老虎”。本系统在工程上刻意做了四个选择："
    )
    r.bullets(
        [
            "**零第三方依赖**：只用 Python 标准库，安装包不到 2 MB，不需要 GPU，普通笔记本即可运行；",
            "**离线可用**：没有大模型密钥时使用内置规划器，不调用任何云端 API，推理碳足迹接近于零；",
            "**按需计算**：所有指标现场计算，不做预训练、不加载模型权重，内存占用约 60 MB；",
            "**部署轻量**：单进程 HTTP 服务，可跑在 512 MB 内存的免费实例上，避免为演示长期占用算力。",
        ]
    )

    # ------------------------------------------------------------------ 3
    r.h1("3  系统设计与实现")
    r.h2("3.1  设计原则与技术选型")
    r.p("系统遵循三条原则：**数字可复算**（任何结论都能用公式验证）、**模型只表达**（大模型不产生数字）、"
        "**离线可演示**（断网也能完成全部核心功能）。技术选型围绕这三条原则展开。")
    r.table(
        ["需求", "选择", "理由"],
        [
            ["Web 服务", "Python 标准库 http.server", "零依赖、单文件启动，免费实例也能跑"],
            ["前端", "原生 HTML/CSS/JS，无构建", "没有 npm 与打包步骤，改完即生效"],
            ["知识库检索", "自研中文 BM25", "无需向量模型与 GPU，离线可用，结果可解释"],
            ["大模型接入", "OpenAI 兼容 HTTP 协议", "DeepSeek、通义、Kimi、Ollama 均可，换模型只改环境变量"],
            ["计算内核", "纯函数 + dataclass", "便于单元测试与公式校验，无隐藏状态"],
            ["部署", "Docker / Render / 临时隧道", "兼顾稳定托管与现场演示"],
        ],
        [3.4, 6.0, 6.4],
    )
    r.p(
        "放弃 FastAPI 与向量数据库并非“偷懒”，而是权衡：课程演示环境不一定能联网安装依赖，而 7 篇文档的规模"
        "用 BM25 已经足够；把复杂度留给领域模型，而不是基础设施。"
    )

    r.h2("3.2  总体架构")
    r.figure(arch, "图 2  水智绿算系统分层架构")
    r.p(
        "自上而下分五层：浏览器负责交互与可视化；HTTP 服务暴露 REST 接口；Agent 层决定“调用哪个工具、调用几次”；"
        "ToolBox 把计算与检索包装成大模型可调用的函数；最底层是确定性计算内核与数据/知识库。"
    )
    r.p(
        "关键设计是**两条路径共用一套工具**：接入大模型时，模型通过 function calling 选择工具；未接入时，"
        "内置规划器用规则完成同样的编排。因此离线与在线的数字完全一致，区别只在表达的自然程度。"
    )

    r.h2("3.3  计算内核")
    r.p(
        "计算内核由 engine.py 与 greenscale.py 组成，前者负责训练/推理的算力、能耗、碳排与成本，后者负责"
        "绿电与水电中和。所有输入都做范围校验，异常输入不会静默通过，而是转成告警返回给用户。"
    )
    r.p("训练测算的核心逻辑（节选）：")
    r.code(
        "flops = 6.0 * params_active * 1e9 * tokens * 1e12\n"
        "gpu_hours = flops / (peak_tflops * 1e12 * mfu * 3600)\n"
        "cards = ceil(gpu_hours / (duration_days * 24))\n"
        "it_kw = cards * gpu_power_kw * (1 + node_overhead)\n"
        "facility_kwh = it_kw * pue * duration_days * 24\n"
        "emissions_t = facility_kwh * grid_factor * (1 - green_share) / 1000"
    )
    r.p(
        "内核还内置了三类“防呆”：显存校验（按每参数 16 字节估算最少卡数，不足时告警）、欠训练校验"
        "（token/参数低于 20 时提示）、规模校验（百 B 级全量预训练提示改用 LoRA）。这些检查让非专业用户"
        "也能发现明显不合理的输入。"
    )
    r.p(
        "推理测算则按“吞吐反推能耗”：以 H100 的单卡吞吐为基准，按显存带宽比例缩放到目标卡型，再乘副本数；"
        "服务按 7×24 常驻计算，空载功率取满载的 35%，避免把“只跑 6 小时”误算成“只耗 6 小时电”。"
    )

    r.h2("3.4  知识库检索")
    r.p(
        "知识库由 7 篇 Markdown 文档组成，覆盖绿色算力概念、训练与推理能耗、水电中和、水利 AI 场景、电网因子"
        "与完整案例。检索分三步：按二级标题分块（超长段落再切分）；对中文按“单字 + 二元组”、英文按词建立"
        "倒排索引；用 BM25 打分，并对小节标题与专业缩写额外加权。"
    )
    r.p(
        "实践中发现两个问题并做了针对性优化：一是“PUE 和 CUE 有什么区别”这类问题会被“什么是绿色算力”"
        "这类短文档抢走排名，于是增加了缩写命中加权；二是通用问句（“有什么区别”）会干扰排序，于是把疑问词"
        "加入停用词，并让“多指标对比”问题走专门路径，直接抽取两条定义与关系式。"
    )

    r.h2("3.5  工具调用")
    r.p("系统向大模型暴露 5 个工具，全部以 JSON Schema 描述参数，返回值统一为“摘要 + 结构化数据”：")
    r.table(
        ["工具", "关键参数", "返回内容"],
        [
            ["estimate_training", "model, tokens_t, gpu, duration_days/gpu_count, mfu, pue, region, green_share, mode", "卡时、卡数、电量、碳排、费用、告警"],
            ["estimate_inference", "model, tokens_per_day, gpu, region, pue, days", "吞吐、单 token 能耗、日/年电量、碳排"],
            ["compare_models", "models[], tokens_t, gpu, region, mode", "多模型对比表与相对比例"],
            ["plan_green_offset", "emissions_t, region, station, include_lifecycle", "所需绿电、满发小时、水量、替代方案"],
            ["search_knowledge", "query, top_k", "带出处的知识片段"],
        ],
        [3.4, 8.0, 4.3],
    )
    r.p(
        "工具的返回值同时服务两类消费者：`summary` 是给离线模式直接展示的 Markdown 表格，`data` 是给大模型"
        "二次组织语言、给前端画指标卡的结构化数据。这样“一次计算”可以有两种表达，而不必重复实现。"
    )

    r.h2("3.6  智能体编排与兜底策略")
    r.p(
        "在线模式采用函数调用循环：把系统提示词、历史对话与用户问题发给模型，模型返回 tool_calls，系统执行工具"
        "并把结果回填，最多 6 轮，直到模型给出最终回答。每一轮都记录工具名、参数、耗时与成败，前端以“轨迹"
        "标签”展示，便于教师观察智能体到底做了什么。"
    )
    r.p(
        "离线模式是一个确定性规划器：先做意图识别（训练/推理/中和/对比/知识），再做槽位抽取（模型、卡型、"
        "省份、token、天数、PUE、绿电占比、电站），然后按意图编排工具，最后用模板生成结论、指标表、解读、"
        "假设与建议。它不追求语言华丽，但保证结构稳定、数字正确。"
    )
    r.p(
        "两者之间还有一层兜底：配置了密钥但接口超时或报错时，系统自动切换到离线规划器，并在回答顶部说明"
        "“大模型接口暂不可用，已切换”，避免答辩现场因网络问题“开天窗”。"
    )
    r.p(
        "会话记忆让追问成为可能：系统记住上一轮的模型、token、地区与任务类型，用户只说“那换成云南呢”，"
        "就能在保留其余参数的前提下重算。这属于典型的多步骤任务处理。"
    )

    r.h2("3.7  核心提示词")
    r.p(
        "提示词的核心不是“你是一位专家”，而是四条硬约束：数字必须来自工具、信息不足给默认值并说明假设、"
        "概念题先检索知识库、选型题做同口径对比。摘录如下："
    )
    r.code(
        "## 工具使用规则（必须遵守）\n"
        "- 任何数字都必须来自工具调用，绝不允许自行编造 GPU 数量、耗电量、碳排量。\n"
        "- 用户只说了“70B”“训练多少天”时，先用合理默认值调用工具，并说明假设。\n"
        "- 需要“训练 + 中和”两步结论时，先 estimate_training 得到排放量，\n"
        "  再把该排放量传给 plan_green_offset，不要手算。\n"
        "- 工具返回 ok=false 时，说明原因并给出修正建议，不得忽略错误。"
    )
    r.p(
        "提示词里还写入了领域常识（H100 约 494 TFLOPS、70B/15T 约 600~900 万卡时、云南因子约 0.20），"
        "要求模型在结果与常识偏差超过 30% 时主动提示用户检查输入。这相当于给模型一个“量纲直觉”，"
        "让它在工具出错时也能察觉异常。"
    )

    r.h2("3.8  前端界面与接口")
    r.figure(IMAGES / "ui-chat.png", "图 3  对话界面与结构化指标（四川部署案例）")
    r.p(
        "界面分三栏：左侧是快捷提问与知识库目录，中间是对话流，右侧是本次测算的关键指标、减排路径条与假设"
        "列表。回答中的表格、告警、建议都由结构化数据渲染，而不是模型自由发挥的文本，保证排版稳定。"
    )
    r.p(
        "交互上做了几个细节：Enter 发送、Shift+Enter 换行；工具调用以绿色标签展示耗时；支持 `#q=` 深链，"
        "可以把一个具体问题直接分享成链接；移动端自动收起两侧栏。"
    )
    r.p("后端接口保持最小集合：")
    r.table(
        ["方法", "路径", "说明"],
        [
            ["GET", "/api/health", "运行模式、知识库规模、目录统计"],
            ["GET", "/api/catalog", "模型、加速卡、地区、电站、制冷方案"],
            ["POST", "/api/chat", "对话：返回回答、工具轨迹、结构化数据"],
            ["POST", "/api/estimate", "直接测算，不经过对话"],
            ["GET", "/api/knowledge", "知识库文档目录"],
        ],
        [2.2, 4.8, 8.8],
    )

    r.h2("3.9  部署与在线发布")
    r.p(
        "项目提供三种发布方式：Docker 镜像（任意云主机）、Render 免费 Web Service（固定域名，推荐提交使用）、"
        "以及 SSH 反向隧道（无需账号，适合现场演示，但依赖本机开机且地址会变化）。"
    )
    r.p(
        "Render 的启动命令为 `python run.py --host 0.0.0.0 --port $PORT`，由于零依赖，构建命令可以留空，"
        "从推送代码到拿到域名通常不超过两分钟。免费实例 15 分钟无访问会休眠，首次打开需等待约 30~60 秒唤醒。"
    )

    # ------------------------------------------------------------------ 4
    r.h1("4  功能测试与优化")
    r.h2("4.1  测试环境与方法")
    r.table(
        ["项目", "配置"],
        [
            ["操作系统", "Windows 11"],
            ["运行环境", "Python 3.15.2（纯标准库）"],
            ["浏览器", "Microsoft Edge，1500×940"],
            ["测试方式", "单元测试 + HTTP 接口 + 浏览器对话三通道交叉验证"],
            ["测试数据", "12 个模型、8 种卡、32 个地区、12 座水电站、7 篇知识文档"],
        ],
        [4.0, 11.0],
    )
    r.p(
        "单元测试覆盖四条计算链路的闭环校验（FLOPs→卡时、功率→电量、电量→碳排、碳排→绿电）、边界条件"
        "（0 token、未知模型、显存不足、绿电 100%、超负载扩容）、知识库检索、智能体 8 类对话流程、HTTP 接口，"
        "以及用 Mock 服务模拟的大模型两轮函数调用。"
    )

    r.h2("4.2  测试用例")
    r.p("共设计 7 个端到端用例（含 1 个多轮追问），全部通过。汇总如下：")
    r.table(
        ["编号", "输入", "实际输出（摘要）", "结果"],
        [
            ["C1", "70B 训练 15 万亿 token，30 天，H100", "8,932,186 卡时；12,406 卡；812.8 万 kWh；4,525.9 t", "通过"],
            ["C2", "C1 + 四川部署，需多少水电中和", "2,206.1 t；891.7 万 kWh；向家坝满发 1.39 h；3,718 万 m³", "通过"],
            ["C3", "对比 7B / 32B / 70B 选型", "584.8 / 2,500.4 / 4,525.9 t，7B 仅为 70B 的 13%", "通过"],
            ["C4", "PUE 和 CUE 有什么区别", "定义表 + 关系式 CUE = PUE × 电网因子 + 工程含义", "通过"],
            ["C5", "每天 5000 万 token 推理，一年耗电", "4×H100；0.43 Wh/1k；1.6 万 kWh；8.7 t/年", "通过"],
            ["C6", "帮我算算大模型要多少电", "追问模型规模与部署参数，不编造数字", "通过"],
            ["C7", "那如果换成云南呢（承接 C2）", "继承参数；1,604.5 t；白鹤滩满发 0.58 h", "通过"],
        ],
        [1.2, 5.0, 8.0, 1.6],
    )
    r.p(
        "以 C2 为例，系统自动完成了两步工具编排：先由 estimate_training 得到 2,206.1 t 排放，再把该值传给"
        "plan_green_offset，没有任何手算。这正是“多步骤任务处理”的直接体现。"
    )

    r.h2("4.3  发现的问题与改进")
    r.table(
        ["问题", "原因", "改进措施"],
        [
            ["“每天 5000 万 token”被当成训练 token", "两类 token 共用一个抽取正则", "先抽取推理负载并从文本剔除，再按上下文识别训练 token"],
            ["“70B 模型一年耗多少电”被判为训练", "模型规模启发式优先级过高", "仅在无其他意图时启用该启发式"],
            ["对比结果出现“仅为自身的 100%”", "基线取了列表第一个模型", "基线改为碳排最大的模型"],
            ["概念题检索到“什么是绿色算力”", "短文档被通用词抬高", "缩写加权 + 多指标概念对照路径"],
            ["消息气泡透明、文字发灰", "入场动画的透明度叠加", "去掉透明度动画，气泡改为不透明底色"],
            ["追问丢失上下文", "没有会话记忆", "增加会话记忆与意图继承"],
            ["只问中和时碳排单位多乘 0.001", "前端单位换算错误", "修正换算"],
        ],
        [5.8, 4.4, 5.6],
    )

    r.h2("4.4  测试结果与性能")
    r.p("51 个单元测试全部通过；接口与页面均做过外网访问验证。主要性能指标如下：")
    r.table(
        ["指标", "数值", "说明"],
        [
            ["首页加载", "约 1.3 s", "本地或公网隧道"],
            ["健康检查", "约 1.8 s", "含首次 TCP 握手"],
            ["对话请求（两步工具）", "1.8~3.6 s", "离线模式，不含大模型思考时间"],
            ["内存占用", "约 60 MB", "单进程，无 GPU"],
            ["测试规模", "51 个单元测试 + 7 个功能用例", "全部通过"],
        ],
        [5.2, 4.2, 6.4],
    )

    # ------------------------------------------------------------------ 5
    r.h1("5  总结与反思")
    r.h2("5.1  完成情况")
    r.p(
        "项目完成了从“领域数据—计算内核—工具—智能体—界面—部署”的完整闭环，对应课程要求的四项能力："
        "知识库检索问答、工具调用与数据处理、多步骤工作流、以及在线发布。所有数字均可由公式复算，"
        "并有 51 个单元测试兜底。"
    )

    r.h2("5.2  应用效果")
    r.table(
        ["结论", "数字"],
        [
            ["70B 模型全量预训练的碳足迹", "4,525.9 tCO₂e（全国平均），相当于 24.7 万棵树一年的固碳量"],
            ["选址的减排效果", "四川 2,206.1 t、云南 1,604.5 t，比河北低 50%~75%"],
            ["水电中和的规模", "向家坝满发 1.39 小时、过流 3,718 万 m³，仅占其年发电量 0.29%"],
            ["行业落地的更优路径", "32B LoRA 微调仅 274 卡时、0.06 tCO₂e，比全量预训练低四个数量级"],
            ["推理不是主要矛盾", "70B 日均 5,000 万 token 推理年排放约 8.7 t，约为训练场景的 1/500"],
        ],
        [5.4, 10.4],
    )
    r.p(
        "这些数字本身构成了项目的“观点”：水利行业引入大模型，碳足迹的大头在训练；而训练需求往往可以通过"
        "“小模型 + 微调 + RAG”大幅压缩。评估工具不应只回答“要多少卡”，更要回答“是否真的需要这么大的卡”。"
    )

    r.h2("5.3  不足与改进方向")
    r.bullets(
        [
            "**估算精度**：6ND 与 MFU 是量级模型，未计网络、存储与故障重跑，实际值通常再高 5%~15%；后续可接入实测吞吐校准。",
            "**数据时效**：电网因子、电价、电站年发电量为公开资料整理的演示数据，正式使用需替换为最新官方数据。",
            "**知识覆盖**：7 篇文档适合演示，生产环境应接入规范全文与历史调度资料，并引入向量检索做混合召回。",
            "**多模态缺失**：大坝巡检的图像理解尚未接入，可作为下一步扩展（视觉模型 + 报告生成）。",
            "**未做微调**：领域表达仍依赖提示词与检索，若数据充足可按模型卡中的 LoRA 方案进一步优化。",
        ]
    )

    r.h2("5.4  课程学习心得")
    r.p(
        "这次作业最大的收获，是把“绿色算力”从几个名词变成了一条能算清楚的链路。以前提到 PUE、CUE、MFU，"
        "能背定义但说不清它们如何影响一个真实项目；当自己动手把 6ND、卡时、PUE、电网因子、水头公式串起来，"
        "才真正理解为什么“选址”比“换卡”更能减碳，为什么“高水头电站”在水量约束下更优。"
    )
    r.p(
        "第二个体会是“数字的可信度”比“回答的漂亮”更重要。大模型很擅长把话说圆，但一旦让它自己编数字，"
        "整个评估就失去意义。因此我们把计算全部放进确定性工具，让模型只做理解和表达——这既是工程约束，"
        "也是对“AI 辅助决策”的一种敬畏。"
    )
    r.p(
        "第三个体会是关于取舍。为了零依赖，我们放弃了 FastAPI 和向量数据库；为了离线可演示，我们写了一"
        "套规则规划器。这些选择让系统看起来“不够时髦”，但换来了在任何一台电脑上双击即可运行、断网也能"
        "讲清楚的确定性。绿色算力强调“用更少的资源做同样的事”，软件工程其实也一样。"
    )

    # ------------------------------------------------------------------ 附录
    r.h1("附录 A  运行与复现说明")
    r.p("本地运行（无需安装任何依赖）：")
    r.code("cd GreenComputingPower\npython run.py            # http://127.0.0.1:8000\npython run.py --open     # 自动打开浏览器")
    r.p("运行测试：")
    r.code("python -m unittest discover -s tests -v    # 51 个测试")
    r.p("接入在线大模型（可选）：")
    r.code("copy .env.example .env\n# 填入 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL\npython run.py")
    r.p("打包提交：`python 打包提交.py --group \"第X组\" --name \"水智绿算\" --members \"张三,李四,王五,赵六,钱七\"`")

    r.h1("附录 B  数据来源")
    r.bullets(
        [
            "Meta，《The Llama 3 Herd of Models》，2024：模型规模、训练 token、参考卡时。",
            "DeepSeek-AI，《DeepSeek-V3 Technical Report》，2024：MoE 结构与 2.788M H800 卡时。",
            "Brown et al.，《Language Models are Few-Shot Learners》，2020：GPT-3 计算量基准。",
            "生态环境部，《2022 年电力二氧化碳排放因子》：分省电网因子（演示用近似值）。",
            "国家发展改革委等，《算力基础设施高质量发展行动计划》，2023：PUE 政策目标。",
            "《数据中心设计规范》GB 50174：制冷方案与 PUE 取值参考。",
            "中国长江三峡集团、国家能源局公开资料：水电站装机、年发电量、额定水头。",
        ]
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    r.doc.save(OUT)
    return OUT


if __name__ == "__main__":
    path = build()
    print(f"saved: {path} ({path.stat().st_size/1024:.1f} KB)")
