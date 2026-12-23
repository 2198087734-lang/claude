"""阶段 0 冒烟测试：显示一段中文文字和一张中文图表（全部为虚构数据）。

.venv/bin/python tests/smoke_window.py           打开窗口，手动关闭
.venv/bin/python tests/smoke_window.py --check   自动检查并截图到 .cache/smoke/，随后退出
"""

import os
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 必须在导入 matplotlib 之前设置，避免缓存写到项目外
os.environ["MPLCONFIGDIR"] = str(ROOT / ".cache" / "matplotlib")
os.environ["QT_API"] = "pyside6"
Path(os.environ["MPLCONFIGDIR"]).mkdir(parents=True, exist_ok=True)

import matplotlib

matplotlib.use("QtAgg")

from matplotlib import font_manager
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QTimer, qVersion
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

FONT_CANDIDATES = ["Hiragino Sans GB", "Heiti SC", "STHeiti", "Arial Unicode MS"]
CATEGORIES = ["餐饮", "交通", "房租", "学习", "娱乐"]
AMOUNTS = [620, 110, 1500, 240, 180]
TITLE = "本月支出分类（虚构数据）"
Y_LABEL = "金额（PLN）"
INTRO = "个人财务管理系统：环境验证\n今日剩余可用 15.00 PLN，汇率 1 PLN = 1.90 CNY（测试值）"
# 额外覆盖后续界面会用到的字和波兰语字母
EXTRA = "预算超支储蓄换汇手续费备注导出恢复，。：；？！￥ąćęłńóśźż ĄĆĘŁŃÓŚŹŻ−"


def missing_glyphs(family: str, text: str) -> list[str] | None:
    """返回字体缺少的字符；找不到该字体时返回 None。"""
    try:
        path = font_manager.findfont(family, fallback_to_default=False)
    except ValueError:
        return None
    charmap = font_manager.get_font(path).get_charmap()
    return sorted({c for c in text if not c.isspace() and ord(c) not in charmap})


def choose_font() -> str:
    text = "".join(CATEGORIES) + TITLE + Y_LABEL + INTRO + EXTRA + "0123456789.-"
    chosen = None
    for family in FONT_CANDIDATES:
        missing = missing_glyphs(family, text)
        if missing is None:
            print(f"字体 {family}: 未找到")
        elif missing:
            print(f"字体 {family}: 缺 {len(missing)} 个字符 {''.join(missing)}")
        else:
            print(f"字体 {family}: 不缺字")
            chosen = chosen or family
    if chosen is None:
        sys.exit("没有找到不缺字的中文字体")
    print(f"图表选用字体: {chosen}")
    return chosen


class SmokeWindow(QWidget):
    def __init__(self, family: str) -> None:
        super().__init__()
        self.setWindowTitle("阶段 0 环境验证")
        self.resize(760, 560)
        label = QLabel(INTRO)
        label.setStyleSheet("font-size: 18px;")

        matplotlib.rcParams["font.family"] = [family]
        figure = Figure(layout="constrained")
        axes = figure.add_subplot()
        bars = axes.bar(CATEGORIES, AMOUNTS, color="#3b7dd8")
        axes.bar_label(bars)
        axes.set_title(TITLE)
        axes.set_ylabel(Y_LABEL)
        self.canvas = FigureCanvasQTAgg(figure)

        layout = QVBoxLayout(self)
        layout.addWidget(label)
        layout.addWidget(self.canvas, stretch=1)


def main() -> int:
    check = "--check" in sys.argv[1:]
    print(
        f"Python {sys.version.split()[0]} / Qt {qVersion()} / Matplotlib {matplotlib.__version__}"
    )
    app = QApplication(sys.argv[:1])
    print(f"Qt 平台: {app.platformName()}")
    window = SmokeWindow(choose_font())
    window.show()
    window.raise_()
    if not check:
        return app.exec()

    result = {"ok": False}

    def finish() -> None:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            window.canvas.draw()
        problems = [str(w.message) for w in caught]
        out = ROOT / ".cache" / "smoke" / "window.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        saved = window.grab().save(str(out))
        visible = window.isVisible() and window.windowHandle().isExposed()
        print(
            f"窗口已显示: {visible}；绘图警告: {problems or '无'}；截图: {out if saved else '失败'}"
        )
        result["ok"] = visible and saved and not problems
        app.quit()

    QTimer.singleShot(1500, finish)
    app.exec()
    print("检查通过" if result["ok"] else "检查失败")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
